"""Stage 2 through `bake e2e`: from the simulator to `mart.payment_daily`, on one throwaway platform; needs Docker."""

import json
import subprocess
import threading
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

import pytest

from scripts.bakefile.locations import DBT_LEAF
from tests.acceptance.checks import (
    Rows,
    recorded_rates,
    row_differences,
    total_differences,
)
from tests.acceptance.constants import (
    DATES,
    LAKEHOUSE_SCHEMAS,
    PAYMENTS_PER_DATE,
    POSTGRES_TABLES,
    RATE_DATES,
)
from tests.acceptance.stack import ECB_FILE, Stack, throwaway_platform
from tests.helpers import REPO

CORE = {"store", "postgres", "polaris"}
Rates = dict[tuple[str, str], Decimal]
DAYS = DATES[:2]
# the four dates' fixtures through the leaf's models up to `amount_eur`, in one dbt run on DuckDB
DUCKDB_AMOUNTS = """
import json, os, subprocess, sys
from pathlib import Path
from test_build_day import DAYS, LEAF, land, reader
folder = Path(sys.argv[1])
database = folder / "pay.duckdb"
for day in DAYS:
    land(database, day)
variables = {"logical_date": DAYS[-1], "loaded_at": f"{DAYS[-1]} 23:00:00+00:00"}
subprocess.run(
    ["dbt", "run", "--project-dir", LEAF, "--profiles-dir", LEAF, "--target", "fixture"]
    + ["--select", "+int__payment_fx_converted", "--vars", json.dumps(variables)],
    env=os.environ
    | {
        "DBT_DUCKDB_PATH": str(database),
        "DBT_TARGET_PATH": str(folder / "target"),
        "DBT_LOG_PATH": str(folder / "logs"),
    },
    check=True,
)
rows = reader(database)(
    "select payment_id, cast(amount as varchar), cast(units_per_eur as varchar),"
    " cast(amount_eur as varchar) from stg.payment"
    " join int.payment_fx_converted using (payment_id) order by payment_id"
)
(folder / "amounts.json").write_text(json.dumps(rows))
"""


@dataclass
class Watch:
    """The project's running services, each time they were looked at."""

    samples: list[set[str]] = field(default_factory=list)

    def saw(self, *services: str) -> bool:
        return any(sample >= set(services) for sample in self.samples)


def running_services(project: str) -> set[str]:
    result = subprocess.run(
        ["docker", "ps", "--filter", f"label=com.docker.compose.project={project}"]
        + ["--format", '{{.Label "com.docker.compose.service"}}'],
        capture_output=True,
        text=True,
        check=True,
    )
    return set(result.stdout.split())


@contextmanager
def watched(project: str) -> Generator[Watch]:
    """Look at the running services twice a second until the block ends."""
    watch, done = Watch(), threading.Event()

    def look() -> None:
        while not done.wait(0.5):
            watch.samples.append(running_services(project))

    thread = threading.Thread(target=look)
    thread.start()
    try:
        yield watch
    finally:
        done.set()
        thread.join()


@dataclass(frozen=True)
class TwoDays:
    stack: Stack
    watch: Watch
    running_after: set[str]
    before_rerun: dict[str, str]
    after_rerun: dict[str, str]


def all_hashes(stack: Stack) -> dict[str, str]:
    return stack.lakehouse_hashes(LAKEHOUSE_SCHEMAS) | stack.postgres_hashes(
        POSTGRES_TABLES
    )


@pytest.fixture(scope="module")
def platform() -> Generator[Stack]:
    with throwaway_platform() as stack:
        stack.run("up")
        yield stack


@pytest.fixture(scope="module")
def two_days(platform: Stack) -> TwoDays:
    with watched(platform.project) as watch:
        for day in DAYS:
            platform.run("e2e", "2-batch", "--logical-date", day)
    running_after = running_services(platform.project)
    before = all_hashes(platform)
    platform.run("e2e", "2-batch", "--logical-date", DAYS[-1])
    return TwoDays(platform, watch, running_after, before, all_hashes(platform))


def test_counts_and_sums_agree_from_postgres_to_the_fact(two_days: TwoDays) -> None:
    [source] = two_days.stack.postgres(
        "select cast(created_at at time zone 'UTC' as date), currency, count(*), sum(amount)"
        " from payment group by 1, 2"
    )
    raw, fact = two_days.stack.trino(
        "select _logical_date, currency, count(*), sum(amount)"
        " from pay.raw.oltp_payments group by 1, 2",
        "select payment_date, currency, count(*), sum(amount)"
        " from pay.fact.payment group by 1, 2",
    )

    assert sum(row[2] for row in source.rows) == len(DAYS) * PAYMENTS_PER_DATE
    assert total_differences("raw.oltp_payments", source.rows, raw.rows) == []
    assert total_differences("fact.payment", source.rows, fact.rows) == []


def test_running_the_last_date_again_changes_no_table(two_days: TwoDays) -> None:
    assert two_days.after_rerun == two_days.before_rerun


def expected_mart(payments: Rows, merchants: Rows, rates: Rates) -> Rows:
    """The mart's rows worked out in decimals from the source payments, each day's merchants and the recorded rates."""
    risks = {(day, merchant): risk for day, merchant, risk in merchants}
    amounts: dict[tuple[object, object], list[tuple[Decimal, bool]]] = {}
    for day, merchant, currency, amount, status in payments:
        rate = (
            Decimal(1)
            if currency == "EUR"
            else rates[str(currency), RATE_DATES[str(day)]]
        )
        euros = (Decimal(str(amount)) / rate).quantize(Decimal("0.01"), ROUND_HALF_UP)
        group = amounts.setdefault((day, risks[day, merchant]), [])
        group.append((euros, status == "approved"))
    rows = []
    for (day, risk), group in amounts.items():
        approved = [euros for euros, is_approved in group if is_approved]
        counts = len(group), len(approved), len(group) - len(approved)
        total = sum((euros for euros, _ in group), Decimal())
        rows.append((day, risk, *counts, total, sum(approved, Decimal())))
    return rows


def test_the_daily_mart_equals_the_source_at_the_recorded_rates(
    two_days: TwoDays,
) -> None:
    [payments] = two_days.stack.postgres(
        "select cast(created_at at time zone 'UTC' as date), merchant_id, currency,"
        " amount, status from payment"
    )
    merchants, mart = two_days.stack.trino(
        "select _logical_date, merchant_id, risk_category from pay.raw.oltp_merchants",
        "select payment_date, risk_category, payment_count, approved_count,"
        " declined_count, amount_eur, approved_amount_eur from pay.mart.payment_daily",
    )
    rates = recorded_rates(ECB_FILE.read_text())

    expected = expected_mart(payments.rows, merchants.rows, rates)
    actual = [(*row[:5], Decimal(row[5]), Decimal(row[6])) for row in mart.rows]
    assert {row[0] for row in expected} == set(DAYS)
    assert row_differences("mart.payment_daily", expected, actual) == []


def test_spark_has_exited_before_trino_starts_and_only_the_core_stays(
    two_days: TwoDays,
) -> None:
    assert two_days.watch.saw("spark")
    assert two_days.watch.saw("trino")
    assert not two_days.watch.saw("spark", "trino")
    assert two_days.running_after == CORE


def test_amount_eur_of_the_fixture_payments_is_the_same_as_on_duckdb(
    platform: Stack,
) -> None:
    """The model's own expression on Trino, against the leaf's DuckDB build: `sa-dbt` may not write the fixtures to `raw`."""
    leaf = REPO / DBT_LEAF
    subprocess.run(
        ["uv", "run", "--project", str(leaf), "python", "-c", DUCKDB_AMOUNTS]
        + [str(platform.folder)],
        cwd=leaf / "tests/unit",
        check=True,
    )
    duckdb = json.loads((platform.folder / "amounts.json").read_text())
    model = (leaf / "models/int/int__payment_fx_converted.sql").read_text()
    expression = model.split("payment.payment_id,")[1].split(" as amount_eur")[0]
    values = ", ".join(
        f"('{payment_id}', cast('{amount}' as decimal(12, 2)),"
        f" cast('{rate}' as decimal(18, 8)))"
        for payment_id, amount, rate, _ in duckdb
    )

    [trino] = platform.trino(
        f"with fixture (payment_id, amount, units_per_eur) as (values {values})"
        f" select payment.payment_id, {expression} as amount_eur"
        " from fixture as payment"
        " join fixture as rate on payment.payment_id = rate.payment_id"
    )

    assert len(duckdb) == 48
    expected = [[payment_id, amount_eur] for payment_id, _, _, amount_eur in duckdb]
    assert row_differences("amount_eur", expected, trino.rows) == []


def test_a_failed_dbt_build_fails_the_stage_and_leaves_no_trino(
    platform: Stack,
) -> None:
    # dbt cannot make its target folder inside a file
    a_file = platform.folder / "a-file"
    a_file.touch()
    broken = Stack(
        platform.project,
        platform.folder,
        platform.env | {"DBT_TARGET_PATH": str(a_file / "target")},
    )

    with watched(platform.project) as watch:
        code, output = broken.bake("e2e", "2-batch", "--logical-date", DAYS[0])

    assert code != 0
    assert "NotADirectoryError" in output
    assert watch.saw("trino")
    assert running_services(platform.project) == CORE
