import os
import subprocess
from collections.abc import Iterator
from typing import Any

import pyarrow as pa
import pytest
from conftest import Platform
from helpers import (
    CATALOG,
    REPO,
    bake_ok,
    catalog,
    compose,
    new_project,
    store_under_test,
)
from object_store import store_secret
from platform_kit.images import env_file
from pyiceberg.exceptions import ForbiddenError
from pyiceberg.table import Table

from polaris import PIN_FILE, PolarisApi, PolarisCompose, local_secret

SCHEMA = pa.schema([("id", pa.int64())])
NAMESPACES = ("raw", "int", "stg", "dim", "fact", "mart")
CATALOG_PATH = f"/api/management/v1/catalogs/{CATALOG}"
PURGE = "polaris.config.drop-with-purge.enabled"


def rows(*ids: int) -> pa.Table:
    return pa.table({"id": list(ids)}, schema=SCHEMA)


def read(table: Table) -> list[int]:
    return sorted(table.scan().to_arrow()["id"].to_pylist())


def write_table(project: str, principal: str, name: str) -> Table:
    table = catalog(project, principal).create_table(name, schema=SCHEMA)
    table.append(rows(1, 2))
    return table


def root_api(project: str) -> PolarisApi:
    url = PolarisCompose(project).url()
    return PolarisApi(url, "root", local_secret("root"))


@pytest.fixture(scope="session")
def raw_table(platform: Platform) -> Iterator[str]:
    write_table(platform.project, "sa-spark", "raw.kept_by_spark")
    yield "raw.kept_by_spark"


def test_a_second_up_reports_nothing_changed(platform: Platform) -> None:
    assert "polaris: created catalog pay" in platform.first_up
    for namespace in NAMESPACES:
        assert f"polaris: created namespace {namespace}" in platform.first_up
    assert "polaris: nothing changed" in platform.second_up
    assert "polaris: nothing changed" not in platform.first_up


def test_the_catalog_has_both_properties_and_a_bucket_per_namespace(
    platform: Platform,
) -> None:
    properties = root_api(platform.project).call("GET", CATALOG_PATH)["properties"]
    assert properties["polaris.config.namespace-custom-location.enabled"] == "true"
    assert properties[PURGE] == "true"
    reader = catalog(platform.project, "sa-dbt")
    for namespace in NAMESPACES:
        location = reader.load_namespace_properties(namespace)["location"]
        assert location == f"s3://bkt-d-pay-{namespace}-k3f9/"


def test_a_table_sa_dbt_writes_in_stg_reads_back(platform: Platform) -> None:
    write_table(platform.project, "sa-dbt", "stg.round_trip")
    table = catalog(platform.project, "sa-dbt").load_table("stg.round_trip")
    assert read(table) == [1, 2]
    assert table.location().startswith("s3://bkt-d-pay-stg-k3f9/")


def test_sa_spark_writes_raw_and_sa_dbt_reads_it(
    platform: Platform, raw_table: str
) -> None:
    assert read(catalog(platform.project, "sa-dbt").load_table(raw_table)) == [1, 2]


def test_sa_dbt_cannot_write_raw(platform: Platform, raw_table: str) -> None:
    dbt = catalog(platform.project, "sa-dbt")
    with pytest.raises(ForbiddenError):
        dbt.create_table("raw.by_dbt", schema=SCHEMA)
    with pytest.raises((ForbiddenError, PermissionError, OSError)):
        dbt.load_table(raw_table).append(rows(3))
    assert read(dbt.load_table(raw_table)) == [1, 2]


@pytest.mark.parametrize("purge", [False, True])
def test_sa_spark_cannot_drop_a_raw_table(
    platform: Platform, raw_table: str, purge: bool
) -> None:
    spark = catalog(platform.project, "sa-spark")
    drop = spark.purge_table if purge else spark.drop_table
    with pytest.raises(ForbiddenError):
        drop(raw_table)
    assert spark.table_exists(raw_table)


def test_a_drop_with_purge_as_sa_dbt_succeeds(platform: Platform) -> None:
    write_table(platform.project, "sa-dbt", "int.dropped")
    dbt = catalog(platform.project, "sa-dbt")
    dbt.purge_table("int.dropped")
    assert not dbt.table_exists("int.dropped")


def test_sa_trino_reads_mart_and_cannot_write_it(platform: Platform) -> None:
    write_table(platform.project, "sa-dbt", "mart.published")
    trino = catalog(platform.project, "sa-trino")
    assert read(trino.load_table("mart.published")) == [1, 2]
    with pytest.raises(ForbiddenError):
        trino.create_table("mart.by_trino", schema=SCHEMA)
    with pytest.raises(ForbiddenError):
        trino.load_namespace_properties("raw")


def test_up_adds_the_purge_property_to_a_catalog_that_lacks_it(
    platform: Platform,
) -> None:
    api = root_api(platform.project)
    current = api.call("GET", CATALOG_PATH)
    properties = {k: v for k, v in current["properties"].items() if k != PURGE}
    api.call(
        "PUT",
        CATALOG_PATH,
        {
            "currentEntityVersion": current["entityVersion"],
            "properties": properties,
        },
    )
    assert PURGE not in api.call("GET", CATALOG_PATH)["properties"]
    printed = bake_ok("up", project=platform.project)
    assert "polaris: updated catalog pay" in printed
    assert api.call("GET", CATALOG_PATH)["properties"][PURGE] == "true"


def test_up_finishes_a_setup_that_stopped_half_way(platform: Platform) -> None:
    api = root_api(platform.project)
    api.call("DELETE", "/api/management/v1/principals/sa-trino")
    api.call("DELETE", f"{CATALOG_PATH}/catalog-roles/cr-sa-trino")
    printed = bake_ok("up", project=platform.project)
    assert "polaris: created principal sa-trino" in printed
    assert "polaris: set the login of principal sa-trino" in printed
    assert catalog(platform.project, "sa-trino").table_exists("dim.none") is False
    assert "polaris: nothing changed" in bake_ok("up", project=platform.project)


@pytest.mark.parametrize(
    ("grant", "scope"),
    [
        ({"type": "namespace", "namespace": ["raw"]}, "raw"),
        (
            {"type": "table", "namespace": ["raw"], "tableName": "kept_by_spark"},
            "raw.kept_by_spark",
        ),
    ],
    ids=["namespace", "table"],
)
def test_up_revokes_a_grant_the_config_does_not_give(
    platform: Platform, raw_table: str, grant: dict[str, Any], scope: str
) -> None:
    root_api(platform.project).call(
        "PUT",
        f"{CATALOG_PATH}/catalog-roles/cr-sa-spark/grants",
        {"grant": {**grant, "privilege": "TABLE_DROP"}},
    )
    printed = bake_ok("up", project=platform.project)
    assert f"polaris: revoked TABLE_DROP on {scope} from sa-spark" in printed
    assert "polaris: nothing changed" in bake_ok("up", project=platform.project)


def test_each_role_holds_exactly_these_grants(platform: Platform) -> None:
    api = root_api(platform.project)
    roles = f"{CATALOG_PATH}/catalog-roles"
    found = {
        role["name"]: sorted(
            ".".join([*grant.get("namespace", [CATALOG]), grant["privilege"]])
            for grant in api.call("GET", f"{roles}/{role['name']}/grants")["grants"]
        )
        for role in api.call("GET", roles)["roles"]
        if role["name"] != "catalog_admin"
    }
    read = {
        "NAMESPACE_READ_PROPERTIES",
        "TABLE_LIST",
        "TABLE_READ_PROPERTIES",
        "TABLE_READ_DATA",
    }
    write = {*read, "TABLE_CREATE", "TABLE_WRITE_PROPERTIES", "TABLE_WRITE_DATA"}
    transform = {*write, "TABLE_DROP"}
    table = {
        "cr-sa-spark": {"raw": write},
        "cr-sa-dbt": {
            "raw": read,
            "int": transform,
            "stg": transform,
            "dim": transform,
            "fact": transform,
            "mart": transform,
        },
        "cr-sa-trino": {"dim": read, "fact": read, "mart": read},
    }
    assert found == {
        role: sorted(
            ["pay.NAMESPACE_LIST"]
            + [f"{on}.{privilege}" for on, held in grants.items() for privilege in held]
        )
        for role, grants in table.items()
    }


def test_no_login_is_printed_logged_or_in_a_command_line(platform: Platform) -> None:
    logs = compose(platform.project, "logs", "--no-log-prefix")
    assert "polaris" in logs.lower()
    services = ("polaris-bootstrap", "polaris")
    ids = compose(platform.project, "ps", "--all", "--quiet", *services).split()
    inspected = [
        subprocess.run(
            ["docker", "inspect", "--format", "{{json .Config.Cmd}} {{json .Args}}", i],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for i in ids
    ]
    assert len(inspected) == 2
    names = ("root", "sa_polaris", "sa-spark", "sa-dbt", "sa-trino")
    secrets = [local_secret(name) for name in names]
    secrets += [store_secret("sa-polaris"), store_under_test().root_secret]
    texts = [platform.first_up, platform.second_up, logs, *inspected]
    # the message must not show the secret it found
    leaked = sum(secret in text for secret in secrets for text in texts)
    assert leaked == 0, "a login shows in output, logs or a command line"


def test_a_table_is_still_there_after_down_and_up(platform: Platform) -> None:
    write_table(platform.project, "sa-dbt", "fact.kept")
    bake_ok("down", project=platform.project, cwd=REPO)
    assert compose(platform.project, "ps", "--all", "--quiet") == ""
    printed = bake_ok("up", project=platform.project, cwd=REPO)
    assert "polaris: nothing changed" in printed
    assert read(catalog(platform.project, "sa-dbt").load_table("fact.kept")) == [1, 2]


def test_down_writes_the_image_env_file_that_up_may_not_have_written() -> None:
    path = env_file(PIN_FILE)
    path.touch()
    # other leaves' tests may read the file now, so it is aged, not deleted
    os.utime(path, (0, 0))
    bake_ok("down", project=new_project())
    assert path.stat().st_mtime > 0
