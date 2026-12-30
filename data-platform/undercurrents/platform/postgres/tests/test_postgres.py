import importlib
import json
import os
import socket
import uuid
from pathlib import Path
from typing import Any

import pytest
from conftest import Platform
from helpers import REPO, bake, bake_ok, compose, new_project, psql_over_network
from platform_kit.images import env_file
from platform_kit.naming import PostgresPrincipal, load_platform_config

from postgres import PIN_FILE, PostgresCompose, PsqlError, provision
from postgres.compose import SERVICE, local_secret

ROLES = ("sa_polaris", "sa_payments", "sa_spark")


def query(project: str, folder: Path, *sqls: str) -> list[dict[str, Any]]:
    out = folder / "out.json"
    statements = [word for sql in sqls for word in ("--sql", sql)]
    bake_ok("query", *statements, "--out", str(out), project=project)
    return json.loads(out.read_text())


def test_a_second_up_reports_no_change(postgres: Platform) -> None:
    changes = [
        *(f"created role {role}" for role in ROLES),
        "created database polaris",
        "created database payments",
        "created schema polaris.polaris_schema",
        "granted sa_spark select on the tables sa_payments creates in payments",
    ]
    for change in changes:
        assert change in postgres.first_up
        assert change not in postgres.second_up
    assert "nothing changed" in postgres.second_up
    assert "nothing changed" not in postgres.first_up


def test_up_prints_and_logs_no_password(postgres: Platform) -> None:
    logs = compose(postgres.project, "logs", SERVICE)
    assert "database system is ready" in logs.stdout, logs.stderr
    for printed in (postgres.first_up, postgres.second_up, logs.stdout):
        for name in ("postgres", *ROLES):
            assert local_secret(name) not in printed


@pytest.mark.parametrize("name", ["sa-b", "sa-broken-long-name"])
def test_a_failing_create_role_shows_no_part_of_the_password(
    postgres: Platform, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    # unlike the real one it does not hold the role's name, which the error does show
    password = "".join(uuid.uuid4().hex for _ in range(3))
    module = importlib.import_module("postgres.provision")
    monkeypatch.setattr(module, "local_secret", lambda _: password)
    # the unquoted `-` is a syntax error, for which psql and the server quote the statement
    with pytest.raises(PsqlError) as failure:
        provision(PostgresCompose(postgres.project), [PostgresPrincipal(name=name)])
    logs = compose(postgres.project, "logs", SERVICE)
    pieces = {password[i : i + 6] for i in range(len(password) - 5)}
    for text in (str(failure.value), logs.stdout + logs.stderr):
        assert 'syntax error at or near "-"' in text
        assert [piece for piece in pieces if piece in text] == []


def test_the_platform_config_names_the_roles() -> None:
    assert [p.name for p in load_platform_config().postgres_principals] == list(ROLES)


def test_sa_spark_reads_a_table_sa_payments_made_and_cannot_write_it(
    postgres: Platform,
) -> None:
    made = psql_over_network(
        postgres.project,
        "sa_payments",
        "payments",
        "create table readable (n int); insert into readable values (7);",
    )
    assert made.returncode == 0, made.stderr
    read = psql_over_network(
        postgres.project, "sa_spark", "payments", "select n from readable;"
    )
    assert read.stdout.strip() == "7", read.stderr
    refused = psql_over_network(
        postgres.project, "sa_spark", "payments", "insert into readable values (8);"
    )
    assert refused.returncode != 0
    assert "permission denied for table readable" in refused.stderr


def test_sa_polaris_creates_tables_in_its_schema(postgres: Platform) -> None:
    made = psql_over_network(
        postgres.project,
        "sa_polaris",
        "polaris",
        "create table polaris_schema.probe (n int);",
    )
    assert made.returncode == 0, made.stderr


def test_the_server_keeps_utc_and_a_small_log(
    postgres: Platform, tmp_path: Path
) -> None:
    results = query(postgres.project, tmp_path, "show timezone", "show max_wal_size")
    assert [result["rows"] for result in results] == [[["UTC"]], [["128MB"]]]


def test_query_writes_typed_results_in_order(
    postgres: Platform, tmp_path: Path
) -> None:
    results = query(
        postgres.project,
        tmp_path,
        "select cast(1.10 as decimal(12,2)) as amount, date '2026-01-01' as day,"
        " null::text as reason, count(*) as n, true as ok, '' as blank,"
        " timestamptz '2026-01-02 03:04:05.000006+07' as at,"
        " E'two\\nlines|x' as odd;",
        "create table typed (n int)",
        "insert into typed values (1), (null) returning n",
        "select n from typed where n > 99 -- none",
        "select 1 as a, 2 as a;",
    )
    assert results == [
        {
            "columns": ["amount", "day", "reason", "n", "ok", "blank", "at", "odd"],
            "rows": [
                [
                    "1.10",
                    "2026-01-01",
                    None,
                    1,
                    True,
                    "",
                    "2026-01-01 20:04:05.000006+00",
                    "two\nlines|x",
                ]
            ],
        },
        {"columns": [], "rows": []},
        {"columns": ["n"], "rows": [[1], [None]]},
        {"columns": ["n"], "rows": []},
        {"columns": ["a", "a"], "rows": [[1, 2]]},
    ]


def test_a_failing_statement_exits_1_with_what_postgres_said(
    postgres: Platform, tmp_path: Path
) -> None:
    out = tmp_path / "out.json"
    result = bake(
        "query",
        "--sql",
        "select * from no_such_table",
        "--out",
        str(out),
        project=postgres.project,
    )
    assert result.returncode == 1
    assert 'relation "no_such_table" does not exist' in result.stdout + result.stderr
    assert "Traceback" not in result.stdout + result.stderr
    assert not out.exists()


@pytest.mark.parametrize(
    "sql",
    [
        "select 1 as n; -- done",
        "select 1 as n; select 2 as m",
        "create table smuggled (); select 1",
        "create table smuggled (); commit; select 1",
        "commit; create table smuggled ()",
        "select 'never closed",
    ],
)
def test_more_or_less_than_one_statement_is_refused_and_has_no_effect(
    postgres: Platform, tmp_path: Path, sql: str
) -> None:
    out = tmp_path / "out.json"
    result = bake("query", "--sql", sql, "--out", str(out), project=postgres.project)
    assert result.returncode == 1
    assert "each --sql takes one complete statement" in result.stdout + result.stderr
    assert "Traceback" not in result.stdout + result.stderr
    assert not out.exists()
    [found] = query(
        postgres.project, tmp_path, "select to_regclass('smuggled')::text as made"
    )
    assert found["rows"] == [[None]]


def test_a_psql_command_inside_a_statement_is_refused_and_has_no_effect(
    postgres: Platform, tmp_path: Path
) -> None:
    out = tmp_path / "out.json"
    sql = "\\r\ncreate table smuggled ();\nselect 1 as n"
    result = bake("query", "--sql", sql, "--out", str(out), project=postgres.project)
    assert result.returncode == 1
    assert "backslash commands are restricted" in result.stdout + result.stderr
    assert not out.exists()
    [found] = query(
        postgres.project, tmp_path, "select to_regclass('smuggled')::text as made"
    )
    assert found["rows"] == [[None]]


def test_a_semicolon_that_ends_no_statement_is_fine(
    postgres: Platform, tmp_path: Path
) -> None:
    results = query(
        postgres.project,
        tmp_path,
        "select 'a;b' as s /* c; d */ -- e; f",
        "create function two() returns int begin atomic select 1; select 2; end;",
        "select two() as n",
    )
    assert results == [
        {"columns": ["s"], "rows": [["a;b"]]},
        {"columns": [], "rows": []},
        {"columns": ["n"], "rows": [[2]]},
    ]


def test_a_missing_out_folder_is_refused_before_any_sql_runs(
    postgres: Platform, tmp_path: Path
) -> None:
    out = tmp_path / "missing" / "out.json"
    result = bake(
        *["query", "--sql", "create table too_early ()", "--out", str(out)],
        project=postgres.project,
    )
    assert result.returncode == 1
    assert "the folder of --out does not exist" in result.stdout + result.stderr
    assert "Traceback" not in result.stdout + result.stderr
    [found] = query(
        postgres.project, tmp_path, "select to_regclass('too_early')::text as made"
    )
    assert found["rows"] == [[None]]


def test_address_reaches_postgres_on_this_computer(postgres: Platform) -> None:
    host, port = bake_ok("address", project=postgres.project).strip().split(":")
    assert host == "127.0.0.1"
    with socket.create_connection((host, int(port)), timeout=5):
        pass


def test_bake_query_postgres_runs_the_leafs_query(
    postgres: Platform,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(REPO))
    root_half = importlib.import_module("scripts.bakefile.query_postgres")
    monkeypatch.chdir(tmp_path)

    def run_leaf(leaf: Path, *args: str) -> None:
        assert REPO / leaf == REPO / "data-platform/undercurrents/platform/postgres"
        bake_ok(*args, project=postgres.project)

    root_half.query_postgres(run_leaf, ["select 1 as n", "select 2 as n"], Path("o"))
    assert [r["rows"] for r in json.loads(Path("o").read_text())] == [[[1]], [[2]]]


def test_up_remakes_what_a_used_volume_lacks(postgres: Platform) -> None:
    dropped = compose(
        postgres.project,
        *["exec", "-T", "postgres", "psql", "--username", "postgres"],
        *["--command", "drop database polaris with (force)"],
    )
    assert dropped.returncode == 0, dropped.stderr
    PostgresCompose(postgres.project).psql(
        "create table ungranted (n int); insert into ungranted values (7);"
        " revoke select on ungranted from sa_spark;",
        database="payments",
        user="sa_payments",
    )
    printed = bake_ok("up", project=postgres.project)
    assert "created database polaris" in printed
    assert "created schema polaris.polaris_schema" in printed
    assert "granted sa_spark select on the existing tables of payments" in printed
    assert "created role" not in printed
    read = psql_over_network(
        postgres.project, "sa_spark", "payments", "select n from ungranted;"
    )
    assert read.stdout.strip() == "7", read.stderr


def test_data_survives_down_and_up(postgres: Platform, tmp_path: Path) -> None:
    query(
        postgres.project,
        tmp_path,
        "create table kept (n int)",
        "insert into kept values (42)",
    )
    bake_ok("down", project=postgres.project)
    assert compose(postgres.project, "ps", "--all", "--quiet").stdout == ""
    assert "nothing changed" in bake_ok("up", project=postgres.project)
    [kept] = query(postgres.project, tmp_path, "select n from kept")
    assert kept["rows"] == [[42]]


def test_down_writes_the_image_env_file_that_up_may_not_have_written() -> None:
    path = env_file(PIN_FILE)
    path.touch()
    # other leaves' tests may read the file now, so it is aged, not deleted
    os.utime(path, (0, 0))
    bake_ok("down", project=new_project())
    assert path.stat().st_mtime > 0
