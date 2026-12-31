"""What the storage credentials reach that Polaris hands an engine with a table."""

import json
import subprocess
import time
from collections.abc import Callable
from typing import Any

import boto3
import pytest
from botocore.exceptions import ClientError
from conftest import Platform
from helpers import catalog, compose, store_under_test
from object_store import StoreCompose, store_secret
from object_store.buckets import s3_client_as
from pyiceberg.exceptions import ForbiddenError
from test_polaris import SCHEMA, write_table

REFUSED = "AccessDenied"


def bucket_and_key(location: str) -> tuple[str, str]:
    bucket, _, key = location.removeprefix("s3://").partition("/")
    return bucket, key.rstrip("/")


def vended(project: str, principal: str, table: str) -> tuple[Any, dict[str, Any]]:
    """S3 with the credentials `principal` gets for `table`, and the properties they came in."""
    properties = catalog(project, principal).load_table(table).io.properties
    address = StoreCompose(project, store_under_test()).s3_address()
    s3 = boto3.client(
        "s3",
        endpoint_url=f"http://{address}",
        aws_access_key_id=properties["s3.access-key-id"],
        aws_secret_access_key=properties["s3.secret-access-key"],
        aws_session_token=properties["s3.session-token"],
        region_name="us-east-1",
    )
    return s3, properties


def refusal(call: Any, **arguments: Any) -> str:
    with pytest.raises(ClientError) as refused:
        call(**arguments)
    return refused.value.response["Error"]["Code"]


def assert_out_of_reach(s3: Any, bucket: str, key: str) -> None:
    probe = {"Bucket": bucket, "Key": f"{key}/data/probe"}
    assert refusal(s3.put_object, **probe, Body=b"outside") == REFUSED
    assert refusal(s3.get_object, **probe) == REFUSED
    assert refusal(s3.delete_object, **probe) == REFUSED
    assert refusal(s3.list_objects_v2, Bucket=bucket, Prefix=f"{key}/") == REFUSED


def test_vended_credentials_write_only_inside_their_table(platform: Platform) -> None:
    project = platform.project
    own = write_table(project, "sa-dbt", "stg.own").location()
    same_start = write_table(project, "sa-dbt", "stg.own_2").location()
    assert same_start.startswith(own)
    elsewhere = write_table(project, "sa-dbt", "fact.elsewhere").location()
    s3, _ = vended(project, "sa-dbt", "stg.own")

    bucket, key = bucket_and_key(own)
    s3.put_object(Bucket=bucket, Key=f"{key}/data/probe", Body=b"inside")
    found = s3.get_object(Bucket=bucket, Key=f"{key}/data/probe")
    assert found["Body"].read() == b"inside"

    for location in (same_start, elsewhere, "s3://bkt-d-pay-exp-site-k3f9/x"):
        bucket, key = bucket_and_key(location)
        assert_out_of_reach(s3, bucket, key)


def plant_by_location(project: str, name: str, target: str) -> None:
    spark = catalog(project, "sa-spark")
    spark.create_table(name, schema=SCHEMA, location=target)


def plant_by_property(project: str, name: str, target: str) -> None:
    spark = catalog(project, "sa-spark")
    spark.create_table(name, schema=SCHEMA, properties={"write.data.path": target})


def plant_by_update(project: str, name: str, target: str) -> None:
    table = catalog(project, "sa-spark").create_table(name, schema=SCHEMA)
    with table.transaction() as transaction:
        transaction.set_properties({"write.data.path": target})


@pytest.mark.parametrize(
    ("plant", "key"),
    [
        (plant_by_location, "planted_by_location"),
        (plant_by_property, "planted_by_property"),
        (plant_by_update, "planted_by_update"),
    ],
)
def test_a_table_cannot_point_its_credentials_at_another_namespace(
    platform: Platform, plant: Callable[[str, str, str], None], key: str
) -> None:
    name, bucket = f"raw.{key}", "bkt-d-pay-fact-k3f9"
    try:
        plant(platform.project, name, f"s3://{bucket}/{key}")
    except ForbiddenError as error:
        # a missing grant is refused with the same status
        assert "Invalid locations" in str(error)
        return
    s3, _ = vended(platform.project, "sa-spark", name)
    assert_out_of_reach(s3, bucket, key)


@pytest.mark.xfail(
    strict=True,
    raises=pytest.fail.Exception,
    reason="raw.ecb lives in the folder where the daily job lands its files",
)
def test_a_raw_table_cannot_delete_landed_files(platform: Platform) -> None:
    project = platform.project
    address = StoreCompose(project, store_under_test()).s3_address()
    job = s3_client_as("sa-spark", store_secret("sa-spark"), address)
    landed = {"Bucket": "bkt-d-pay-raw-k3f9", "Key": "ecb/probe/exr.csv"}
    job.put_object(**landed, Body=b"landed")
    catalog(project, "sa-spark").create_table("raw.ecb", schema=SCHEMA)
    s3, _ = vended(project, "sa-spark", "raw.ecb")
    assert refusal(s3.delete_object, **landed) == REFUSED


def test_a_read_grant_gets_credentials_that_cannot_write(platform: Platform) -> None:
    project = platform.project
    table = write_table(project, "sa-dbt", "dim.read_only").location()
    s3, _ = vended(project, "sa-trino", "dim.read_only")
    bucket, prefix = bucket_and_key(table)
    [first, *_] = s3.list_objects_v2(Bucket=bucket, Prefix=f"{prefix}/")["Contents"]
    assert s3.get_object(Bucket=bucket, Key=first["Key"])["Body"].read()
    for key in (first["Key"], f"{prefix}/data/probe"):
        assert refusal(s3.put_object, Bucket=bucket, Key=key, Body=b"") == REFUSED
        assert refusal(s3.delete_object, Bucket=bucket, Key=key) == REFUSED


def test_vended_credentials_end_within_an_hour(platform: Platform) -> None:
    catalog(platform.project, "sa-dbt").create_table("stg.expiring", schema=SCHEMA)
    _, properties = vended(platform.project, "sa-dbt", "stg.expiring")
    left = int(properties["s3.session-token-expires-at-ms"]) / 1000 - time.time()
    assert 0 < left <= 3600


def test_the_stores_root_key_is_not_in_the_polaris_container(
    platform: Platform,
) -> None:
    store = store_under_test()
    for container in compose(
        platform.project, "ps", "--all", "--quiet", "polaris-bootstrap", "polaris"
    ).split():
        result = subprocess.run(
            ["docker", "inspect", "--format", "{{json .Config.Env}}", container],
            capture_output=True,
            text=True,
            check=True,
        )
        values = [entry.partition("=")[2] for entry in json.loads(result.stdout)]
        # the message must not show what it found
        has_root = any(store.root_user in v or store.root_secret in v for v in values)
        assert not has_root, "the store's root key is in a Polaris container"


def test_no_vended_credential_is_logged(platform: Platform) -> None:
    write_table(platform.project, "sa-dbt", "stg.logged")
    _, properties = vended(platform.project, "sa-dbt", "stg.logged")
    logs = compose(platform.project, "logs", "--no-log-prefix")
    secrets = (properties["s3.secret-access-key"], properties["s3.session-token"])
    # the message must not show the secret it found
    leaked = sum(secret in logs for secret in secrets)
    assert leaked == 0, "a vended credential shows in Polaris's logs"
