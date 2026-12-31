"""The leaf's `simulate` and `finish-day` against the Postgres leaf; needs Docker."""

import csv
import json
import os
import subprocess
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from bake import spawn_env

LEAF = Path(__file__).parent.parent
REPO = LEAF.parents[2]
POSTGRES_LEAF = REPO / "data-platform/undercurrents/platform/postgres"
PASSWORD = "sa_payments-local-secret"
TABLES = ("customer", "card", "merchant", "payment", "simulated_day")
DAYS = ("2026-01-01", "2026-01-02")
SEED = 42
GOLDEN = LEAF / "simulator/testdata/seed42"
# the tables with golden files, by their id column
KEYS = {
    "customer": "customer_id",
    "card": "card_id",
    "merchant": "merchant_id",
    "payment": "payment_id",
}


def child_env(leaf: Path, *, prepend_venv: bool = False) -> dict[str, str]:
    """This environment with `spawn_env`'s changes; a None value there removes a variable."""
    changed = {**os.environ, **spawn_env(leaf, prepend_venv=prepend_venv)}
    return {name: value for name, value in changed.items() if value is not None}


def bake_command(leaf: Path, *args: str) -> list[str]:
    return ["bake", "-C", str(leaf), *args]


def bake_env(leaf: Path, project: str) -> dict[str, str]:
    """The environment root `bake` gives a leaf's `bake`, in `project`."""
    added = {"ENV": "d", "COMPOSE_PROJECT_NAME": project}
    return child_env(leaf, prepend_venv=True) | added


def bake(leaf: Path, *args: str, project: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        bake_command(leaf, *args),
        env=bake_env(leaf, project),
        capture_output=True,
        text=True,
        check=False,
    )


def simulate_args(day: str, seed: int = SEED) -> tuple[str, ...]:
    return ("simulate", "--logical-date", day, "--seed", str(seed))


def simulate(project: str, day: str, seed: int = SEED) -> tuple[int, str]:
    result = bake(LEAF, *simulate_args(day, seed), project=project)
    output = result.stdout + result.stderr
    assert PASSWORD not in output
    return result.returncode, output


def finish_day(project: str, day: str) -> tuple[int, str]:
    result = bake(LEAF, "finish-day", "--logical-date", day, project=project)
    output = result.stdout + result.stderr
    assert PASSWORD not in output
    return result.returncode, output


def start_simulate(project: str, day: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        bake_command(LEAF, *simulate_args(day)),
        env=bake_env(LEAF, project),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def psql_command(project: str, user: str = "sa_payments") -> list[str]:
    return [
        *["docker", "compose", "--project-name", project, "exec", "-T", "postgres"],
        *["psql", "--no-psqlrc", "--quiet", "--tuples-only", "--no-align"],
        *["--set", "ON_ERROR_STOP=1", "--username", user, "--dbname", "payments"],
    ]


def psql(project: str, sql: str, user: str = "sa_payments") -> list[str]:
    result = subprocess.run(
        psql_command(project, user),
        # no compose file of this folder, only the project's containers
        cwd=REPO,
        input=sql,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


def rows(project: str) -> dict[str, list[str]]:
    """Every row of every table as JSON, after the transaction that last wrote it."""
    selects = " union all ".join(
        f"select '{table}', t.xmin::text, row_to_json(t)::text from {table} t"
        for table in TABLES
    )
    found: dict[str, list[str]] = {table: [] for table in TABLES}
    for line in psql(project, f"{selects} order by 1, 3;"):
        table, row = line.split("|", 1)
        found[table].append(row)
    return found


def comparable(row: dict[str, Any]) -> dict[str, Any]:
    """A row of Postgres or of a golden file: times as instants, NULL as the empty text."""
    return {
        name: datetime.fromisoformat(value)
        if name.endswith("_at")
        else ("" if value is None else value)
        for name, value in row.items()
    }


def parsed(lines: list[str]) -> list[tuple[str, dict[str, Any]]]:
    """Each line of `rows` as its transaction and its row, with an amount as its exact text."""
    split = (line.split("|", 1) for line in lines)
    return [(xmin, comparable(json.loads(row, parse_float=str))) for xmin, row in split]


def golden(table: str, day: str) -> dict[str, dict[str, Any]]:
    """The rows `day` writes to `table` by id; no file when it writes none."""
    path = GOLDEN / day / f"{table}.csv"
    if not path.exists():
        return {}
    with path.open(newline="") as file:
        return {row[KEYS[table]]: comparable(row) for row in csv.DictReader(file)}


def kill_simulator(project: str) -> None:
    """SIGKILL the project's running simulator container."""
    labels = {"project": project, "service": "payments-simulator"}
    filters = [f"--filter=label=com.docker.compose.{k}={v}" for k, v in labels.items()]
    listed = subprocess.run(
        ["docker", "ps", "--quiet", *filters],
        capture_output=True,
        text=True,
        check=True,
    )
    [container] = listed.stdout.split()
    subprocess.run(["docker", "kill", "--signal", "KILL", container], check=True)


def next_day(project: str) -> date:
    """The day to simulate next, once the last one is finished."""
    [last] = psql(project, "select max(logical_date) from simulated_day;")
    code, output = finish_day(project, last)
    assert code == 0, output
    return date.fromisoformat(last) + timedelta(days=1)


@dataclass(frozen=True)
class Platform:
    """A Postgres of the module's own, after two days were simulated and finished on an empty volume."""

    project: str
    finished_while_empty: tuple[int, str]
    # every table as each day left it, before that day was finished
    after_day: dict[str, dict[str, list[str]]]

    @property
    def after_two_days(self) -> dict[str, list[str]]:
        return self.after_day[DAYS[-1]]


@pytest.fixture(scope="module")
def platform() -> Iterator[Platform]:
    project = f"dpbox-test-{uuid.uuid4().hex[:6]}"
    subprocess.run(
        ["uv", "sync", "--frozen", "--all-groups", "--all-extras"],
        cwd=POSTGRES_LEAF,
        env=child_env(POSTGRES_LEAF),
        check=True,
    )
    try:
        up = bake(POSTGRES_LEAF, "up", project=project)
        assert up.returncode == 0, up.stdout + up.stderr
        finished_while_empty = finish_day(project, DAYS[0])
        after_day = {}
        for day in DAYS:
            code, output = simulate(project, day)
            assert code == 0, output
            after_day[day] = rows(project)
            code, output = finish_day(project, day)
            assert code == 0, output
        yield Platform(project, finished_while_empty, after_day)
    finally:
        down = bake(POSTGRES_LEAF, "down", "--volumes", project=project)
        assert down.returncode == 0, down.stdout + down.stderr


def test_two_days_give_2000_payments_and_2_simulated_days(platform: Platform) -> None:
    assert len(platform.after_two_days["payment"]) == 2_000
    assert len(platform.after_two_days["simulated_day"]) == 2


def test_the_rows_are_the_golden_days(platform: Platform) -> None:
    for table, key in KEYS.items():
        expected: dict[str, dict[str, Any]] = {}
        for day in DAYS:
            expected |= golden(table, day)
        stored = parsed(platform.after_two_days[table])

        assert {row[key]: row for _, row in stored} == expected, table


@pytest.mark.parametrize("day", DAYS)
def test_one_transaction_writes_a_day_and_its_simulated_day(
    platform: Platform, day: str
) -> None:
    [marker] = [
        xmin
        for xmin, row in parsed(platform.after_day[day]["simulated_day"])
        if row["logical_date"] == day
    ]
    xmins = {marker}
    for table, key in KEYS.items():
        stored = parsed(platform.after_day[day][table])
        by_id = {row[key]: xmin for xmin, row in stored}
        xmins |= {by_id[i] for i in golden(table, day)}

    assert len(xmins) == 1, xmins


@pytest.mark.parametrize("day", DAYS)
def test_a_rerun_exits_0_and_changes_no_row(platform: Platform, day: str) -> None:
    before = rows(platform.project)

    code, output = simulate(platform.project, day)

    assert code == 0, output
    assert rows(platform.project) == before


def test_a_rerun_with_another_seed_exits_1_and_changes_nothing(
    platform: Platform,
) -> None:
    before = rows(platform.project)

    code, output = simulate(platform.project, DAYS[0], seed=43)

    assert code == 1, output
    assert "was simulated with seed 42, not 43" in output
    assert "Traceback" not in output
    assert rows(platform.project) == before


def test_skipping_a_day_exits_1_and_names_the_expected_date(
    platform: Platform,
) -> None:
    expected = next_day(platform.project)
    before = rows(platform.project)

    code, output = simulate(platform.project, str(expected + timedelta(days=1)))

    assert code == 1, output
    assert f"the next logical date to simulate is {expected}" in output
    assert rows(platform.project) == before


def test_a_day_not_finished_is_rerun_before_the_next_one(platform: Platform) -> None:
    project = platform.project
    day = next_day(project)
    following = day + timedelta(days=1)
    code, output = simulate(project, str(day))
    assert code == 0, output
    before = rows(project)

    code, output = simulate(project, str(following))

    assert code == 1, output
    assert f"{day} is simulated but not finished: rerun {day} first" in output
    assert rows(project) == before

    code, output = simulate(project, str(day))

    assert code == 0, output
    assert rows(project) == before

    code, output = finish_day(project, str(day))
    assert code == 0, output
    code, output = simulate(project, str(following))

    assert code == 0, output


def test_finishing_a_finished_day_again_exits_0_and_changes_no_row(
    platform: Platform,
) -> None:
    before = rows(platform.project)

    code, output = finish_day(platform.project, DAYS[0])

    assert code == 0, output
    assert rows(platform.project) == before


def test_finishing_a_day_not_simulated_exits_1_and_changes_nothing(
    platform: Platform,
) -> None:
    day = next_day(platform.project)
    before = rows(platform.project)

    code, output = finish_day(platform.project, str(day))

    assert code == 1, output
    assert f"{day} is not simulated" in output
    assert "Traceback" not in output
    assert rows(platform.project) == before


def test_finishing_a_day_on_an_empty_database_says_it_is_not_simulated(
    platform: Platform,
) -> None:
    code, output = platform.finished_while_empty

    assert code == 1, output
    assert f"{DAYS[0]} is not simulated" in output


def test_a_run_that_fails_half_way_leaves_no_row_of_that_day(
    platform: Platform,
) -> None:
    day = next_day(platform.project)
    before = rows(platform.project)
    # the insert of the day's 500th payment fails, after its changes and 499 payments
    psql(
        platform.project,
        "alter table payment add constraint half_way"
        f" check (payment_id <> 'pay_{day:%Y%m%d}_000500');",
    )
    try:
        code, output = simulate(platform.project, str(day))
    finally:
        psql(platform.project, "alter table payment drop constraint half_way;")

    assert code == 1, output
    assert "half_way" in output
    assert rows(platform.project) == before


def test_two_runs_of_one_day_at_once_write_it_once(platform: Platform) -> None:
    project = platform.project
    day = next_day(project)
    payments = len(rows(project)["payment"])
    waiting = (
        "select count(*) from pg_stat_activity"
        " where usename = 'sa_payments' and datname = 'payments'"
        " and wait_event_type = 'Lock';"
    )
    # a third session holds the payments back, so that both runs are inside the day at once
    holder = subprocess.Popen(
        psql_command(project, "postgres"),
        cwd=REPO,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert holder.stdin is not None and holder.stdout is not None
    runs: list[subprocess.Popen[str]] = []
    try:
        holder.stdin.write("begin;\nlock table payment in share mode;\nselect 1;\n")
        holder.stdin.flush()
        assert holder.stdout.readline() == "1\n"
        runs = [start_simulate(project, str(day)) for _ in range(2)]
        deadline = time.monotonic() + 300
        while psql(project, waiting, "postgres") != ["2"]:
            assert time.monotonic() < deadline, "the two runs never both waited"
            assert all(run.poll() is None for run in runs), "a run ended early"
            time.sleep(1)
    finally:
        # closing psql's input ends its transaction and lets the payments in
        holder.communicate(timeout=60)
        outputs = [run.communicate(timeout=300)[0] for run in runs]

    assert [run.returncode for run in runs] == [0, 0], outputs
    assert sum("already simulated" in output for output in outputs) == 1, outputs
    assert len(rows(project)["payment"]) == payments + 1_000


def test_a_killed_run_does_not_block_the_next_run_of_its_day(
    platform: Platform,
) -> None:
    project = platform.project
    day = next_day(project)
    payments = len(rows(project)["payment"])
    asleep = (
        "select count(*) from pg_stat_activity"
        " where usename = 'sa_payments' and datname = 'payments'"
        " and wait_event = 'PgSleep';"
    )
    runs: list[subprocess.Popen[str]] = []
    # the day's 500th payment sleeps, so that the run is killed in the middle of its inserts
    psql(
        project,
        "create function hold() returns trigger language plpgsql"
        " as $$ begin perform pg_sleep(10); return new; end $$;"
        " create trigger hold before insert on payment for each row"
        f" when (new.payment_id = 'pay_{day:%Y%m%d}_000500') execute function hold();",
    )
    try:
        killed = start_simulate(project, str(day))
        runs.append(killed)
        deadline = time.monotonic() + 300
        while psql(project, asleep, "postgres") != ["1"]:
            assert time.monotonic() < deadline, "the run never reached the payment"
            assert killed.poll() is None, "the run ended early"
            time.sleep(0.5)
        kill_simulator(project)
        killed.communicate(timeout=60)
        # the next run does not sleep; the function takes no lock the killed run holds
        psql(
            project,
            "create or replace function hold() returns trigger language plpgsql"
            " as $$ begin return new; end $$;",
        )

        rerun = start_simulate(project, str(day))
        runs.append(rerun)
        output, _ = rerun.communicate(timeout=60)
    finally:
        # a session the killed run left would hold its locks against the clean-up
        psql(
            project,
            "select pg_terminate_backend(pid) from pg_stat_activity"
            " where usename = 'sa_payments';",
            "postgres",
        )
        for run in runs:
            run.communicate(timeout=60)
        psql(project, "drop trigger hold on payment; drop function hold();")

    assert killed.returncode != 0
    assert rerun.returncode == 0, output
    assert f"simulated {day} with seed {SEED}: 1000 payments" in output
    after = rows(project)
    assert len(after["payment"]) == payments + 1_000
    days = [row["logical_date"] for _, row in parsed(after["simulated_day"])]
    assert days.count(str(day)) == 1


def test_the_columns_are_the_specs(platform: Platform) -> None:
    columns = psql(
        platform.project,
        "select table_name, column_name,"
        " case data_type"
        " when 'numeric' then format('numeric(%s,%s)', numeric_precision, numeric_scale)"
        " when 'timestamp with time zone' then format('timestamptz(%s)', datetime_precision)"
        " else data_type end,"
        " case is_nullable when 'YES' then 'null' else 'not null' end"
        " from information_schema.columns where table_schema = 'public'"
        " order by table_name, ordinal_position;",
    )
    expected = {
        "card": "card_id text, customer_id text, brand text, last4 text, status text,"
        " created_at timestamptz(6), updated_at timestamptz(6)",
        "customer": "customer_id text, country_code text, tz text,"
        " created_at timestamptz(6), updated_at timestamptz(6)",
        "merchant": "merchant_id text, name text, risk_category text, country_code text,"
        " tz text, created_at timestamptz(6), updated_at timestamptz(6)",
        "payment": "payment_id text, card_id text, merchant_id text, amount numeric(12,2),"
        " currency text, status text, decline_reason text null,"
        " created_at timestamptz(6), updated_at timestamptz(6)",
        "simulated_day": "logical_date date, seed bigint, payment_count integer,"
        " finished boolean",
    }

    assert columns == [
        "|".join([table, name, kind, "null" if null else "not null"])
        for table, listed in expected.items()
        for name, kind, *null in (column.split(" ") for column in listed.split(", "))
    ]


def test_sa_spark_reads_every_table(platform: Platform) -> None:
    for table in TABLES:
        [count] = psql(platform.project, f"select count(*) from {table};", "sa_spark")
        assert int(count) > 0, table
