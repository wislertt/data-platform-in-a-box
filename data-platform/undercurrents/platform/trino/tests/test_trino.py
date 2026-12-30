"""The leaf's commands against the real core; needs Docker. The tests run in file order on one Trino."""

import json
import subprocess
import urllib.request
from pathlib import Path

import pytest
from helpers import (
    REPO,
    bake,
    bake_ok,
    new_project,
    query,
    refused,
    trino_containers,
)
from polaris import local_secret


@pytest.fixture(scope="module")
def trino(core: str) -> str:
    """The project, with Trino started as `sa-dbt` and a table in `mart`."""
    printed = bake_ok("up", "--principal", "sa-dbt", project=core)
    assert local_secret("sa-dbt") not in printed
    return core


def test_sa_dbt_creates_changes_and_drops_tables_in_int(
    trino: str, tmp_path: Path
) -> None:
    results = query(
        trino,
        tmp_path,
        'create table "int".t (id integer, name varchar)',
        "insert into \"int\".t values (1, 'a'), (2, 'b')",
        "merge into \"int\".t using (values (2, 'B'), (3, 'c')) s(id, name) on t.id = s.id"
        " when matched then update set name = s.name"
        " when not matched then insert values (s.id, s.name)",
        'select id, name from "int".t order by id',
        'create or replace table "int".t as select 9 as id',
        'select id from "int".t',
        'drop table "int".t',
        'show tables from "int"',
    )

    assert results[3]["rows"] == [[1, "a"], [2, "B"], [3, "c"]]
    assert results[5]["rows"] == [[9]]
    assert results[7]["rows"] == []


def test_sa_dbt_cannot_write_raw(trino: str, tmp_path: Path) -> None:
    printed = refused(trino, tmp_path, "create table raw.t (id integer)")

    assert "not authorized" in printed or "Forbidden" in printed
    [left] = query(trino, tmp_path, "show tables from raw")
    assert left["rows"] == []


def test_values_are_strings_except_integers(trino: str, tmp_path: Path) -> None:
    [result] = query(
        trino,
        tmp_path,
        "select 1 as n, cast(1.10 as decimal(12,2)) as amount, date '2026-01-01' as day,"
        " timestamp '2026-01-01 00:00:00.000000 UTC' as at, cast(null as varchar) as none;",
    )

    assert result == {
        "columns": ["n", "amount", "day", "at", "none"],
        "rows": [[1, "1.10", "2026-01-01", "2026-01-01 00:00:00.000000 UTC", None]],
    }


def test_up_with_the_same_principal_keeps_trino_and_another_restarts_it(
    trino: str, tmp_path: Path
) -> None:
    query(
        trino,
        tmp_path,
        "create table mart.t (id integer)",
        "insert into mart.t values (1)",
    )
    started = trino_containers(trino)

    bake_ok("up", "--principal", "sa-dbt", project=trino)
    assert trino_containers(trino) == started

    bake_ok("up", "--principal", "sa-trino", project=trino)
    assert trino_containers(trino) != started


def test_sa_trino_reads_mart_and_cannot_write_it(trino: str, tmp_path: Path) -> None:
    [read] = query(trino, tmp_path, "select id from mart.t")
    printed = refused(trino, tmp_path, "insert into mart.t values (2)")

    assert read["rows"] == [[1]]
    assert "Access Denied" in printed or "not authorized" in printed
    [after] = query(trino, tmp_path, "select id from mart.t")
    assert after["rows"] == [[1]]


def test_address_reaches_trino_and_its_logs_hold_no_secret(trino: str) -> None:
    assert "http://127.0.0.1:" in bake_ok("address", project=trino)
    for container in trino_containers(trino):
        logs = subprocess.run(
            ["docker", "logs", container], capture_output=True, text=True, check=True
        )
        assert local_secret("sa-trino") not in logs.stdout + logs.stderr


def test_down_removes_trino(trino: str, tmp_path: Path) -> None:
    bake_ok("down", project=trino)

    assert trino_containers(trino) == []
    assert "not running" in refused(trino, tmp_path, "select 1")


def test_bake_query_starts_trino_and_stops_it_also_after_a_failed_sql(
    trino: str, tmp_path: Path
) -> None:
    bake_ok("down", project=trino)
    out = tmp_path / "out.json"

    bake_ok(
        *["query", "trino", "--sql", "select 1"],
        *["--sql", "select cast(1.10 as decimal(12,2))", "--out", str(out)],
        project=trino,
        cwd=REPO,
    )
    assert [result["rows"] for result in json.loads(out.read_text())] == [
        [[1]],
        [["1.10"]],
    ]
    assert trino_containers(trino) == []

    failed = bake(
        *["query", "trino", "--sql", "select nothing", "--out", str(out)],
        project=trino,
        cwd=REPO,
    )
    assert failed.returncode != 0
    assert local_secret("sa-dbt") not in failed.stdout + failed.stderr
    assert trino_containers(trino) == []


def test_bake_query_uses_a_running_trino_only_as_its_own_principal(
    trino: str, tmp_path: Path
) -> None:
    bake_ok("up", "--principal", "sa-trino", project=trino)
    started = trino_containers(trino)
    out = tmp_path / "out.json"
    command = ["query", "trino", "--sql", "select id from mart.t", "--out", str(out)]

    refused_run = bake(*command, project=trino, cwd=REPO)
    assert refused_run.returncode == 1
    assert "running as sa-trino" in refused_run.stdout + refused_run.stderr
    assert not out.exists()

    bake_ok(*command, "--principal", "sa-trino", project=trino, cwd=REPO)
    assert json.loads(out.read_text())[0]["rows"] == [[1]]
    assert trino_containers(trino) == started
    bake_ok("down", project=trino)


def test_the_running_container_has_the_memory_bounds_and_no_store_key(
    trino: str,
) -> None:
    bake_ok("up", "--principal", "sa-dbt", project=trino)
    [container] = trino_containers(trino)
    inspected = subprocess.run(
        ["docker", "inspect", container], capture_output=True, text=True, check=True
    )
    found = json.loads(inspected.stdout)[0]
    env = dict(line.split("=", 1) for line in found["Config"]["Env"])

    assert found["HostConfig"]["Memory"] == 2 * 1024**3
    assert not [name for name in env if name.startswith(("AWS_", "STORE_", "S3_"))]
    secrets = [value for value in env.values() if "local-secret" in value]
    assert secrets == [f"sa-dbt:{local_secret('sa-dbt')}"]

    url = bake_ok("address", project=trino).split()[-1]
    status = urllib.request.Request(f"{url}/v1/status", headers={"X-Trino-User": "t"})
    with urllib.request.urlopen(status, timeout=30) as answer:
        heap = json.load(answer)["heapAvailable"]
    assert 0.9 * 1024**3 < heap <= 1024**3
    bake_ok("down", project=trino)


def test_a_result_of_many_pages_comes_back_whole(trino: str, tmp_path: Path) -> None:
    bake_ok("up", "--principal", "sa-dbt", project=trino)

    # about 10 MB, well over the 1 MB Trino sends in one page
    [result] = query(
        trino, tmp_path, "select rpad('', 1000, 'x') from unnest(sequence(1, 10000))"
    )

    assert len(result["rows"]) == 10000


def test_one_sql_holds_one_statement(trino: str, tmp_path: Path) -> None:
    printed = refused(trino, tmp_path, "select 1; select 2")

    assert "SYNTAX_ERROR" in printed
    bake_ok("down", project=trino)


def test_down_works_when_up_never_ran() -> None:
    bake_ok("down", project=new_project())


def test_up_refuses_an_unknown_principal() -> None:
    result = bake("up", "--principal", "sa-nobody", project=new_project())

    assert result.returncode == 1
    assert "sa-trino" in result.stdout + result.stderr
