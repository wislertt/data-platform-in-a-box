import os
import subprocess
from collections.abc import Callable
from datetime import date
from pathlib import Path

import duckdb
import pytest

LEAF = Path(__file__).parents[2]
FIXTURES = LEAF / "tests" / "fixtures" / "raw"
DAYS = ("2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04")
CURRENCIES = ("CHF", "EUR", "GBP", "JPY", "USD")
METADATA = "_logical_date date, _loaded_at timestamptz, _source varchar"
STAMPS = "created_at timestamptz, updated_at timestamptz"
RAW_TABLES = {
    "oltp_payments": "payment_id varchar, card_id varchar, merchant_id varchar, amount decimal(12, 2),"
    f" currency varchar, status varchar, decline_reason varchar, {STAMPS}",
    "oltp_cards": "card_id varchar, customer_id varchar, brand varchar, last4 varchar, status varchar,"
    f" {STAMPS}",
    "oltp_merchants": "merchant_id varchar, name varchar, risk_category varchar, country_code varchar,"
    f" tz varchar, {STAMPS}",
    "ecb_fx_rates": "currency varchar, rate_date date, units_per_eur decimal(18, 8)",
}

Query = Callable[[str], list[tuple]]


def land(database: Path, day: str) -> None:
    """Load one logical date's rows into `raw`, as the ingestion jobs would."""
    with duckdb.connect(database) as connection:
        connection.execute("create schema if not exists raw")
        for table, columns in RAW_TABLES.items():
            connection.execute(
                f"create table if not exists raw.{table} ({columns}, {METADATA})"
            )
            connection.execute(
                f"insert into raw.{table} by name"
                " select * from read_csv(?, header = true, all_varchar = true)"
                " where _logical_date = ?",
                [str(FIXTURES / f"{table}.csv"), day],
            )


def bake_build_day(
    database: Path, day: str, loaded_at: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bake", "build-day", "--logical-date", day, "--loaded-at", loaded_at],
        cwd=LEAF,
        env={
            **os.environ,
            "DBT_DUCKDB_PATH": str(database),
            "DBT_TARGET_PATH": str(database.parent / "target"),
            "DBT_LOG_PATH": str(database.parent / "logs"),
        },
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture(scope="module")
def query(tmp_path_factory: pytest.TempPathFactory) -> Query:
    """The warehouse after the four dates ran in a row, as the chain runs them."""
    database = tmp_path_factory.mktemp("warehouse") / "pay.duckdb"
    for day in DAYS:
        land(database, day)
        run = bake_build_day(database, day, f"{day}T23:00:00+00:00")
        assert run.returncode == 0, run.stdout + run.stderr

    def rows(sql: str) -> list[tuple]:
        with duckdb.connect(database, read_only=True) as connection:
            return connection.execute(sql).fetchall()

    return rows


def test_each_date_uses_the_latest_rate_on_or_before_it_in_every_currency(
    query: Query,
) -> None:
    used = query(
        "select _logical_date, currency, rate_date from stg.fx_rate order by all"
    )

    rate_dates = ["2025-12-31", "2026-01-02", "2026-01-02", "2026-01-02"]
    assert used == [
        (date.fromisoformat(day), currency, date.fromisoformat(rate_date))
        for day, rate_date in zip(DAYS, rate_dates, strict=True)
        for currency in CURRENCIES
    ]


def test_no_rate_dated_after_the_logical_date_is_chosen(query: Query) -> None:
    later_in_raw = (
        "select count(*) from raw.ecb_fx_rates where rate_date > _logical_date"
    )
    later_chosen = "select count(*) from stg.fx_rate where rate_date > _logical_date"

    assert query(later_in_raw)[0][0] > 0
    assert query(later_chosen) == [(0,)]


def test_every_payment_has_its_euro_amount(query: Query) -> None:
    counts = query(
        "select payment._logical_date, count(*), count(converted.amount_eur)"
        " from stg.payment as payment"
        " left join int.payment_fx_converted as converted using (payment_id)"
        " group by all order by all"
    )

    assert counts == [(date.fromisoformat(day), 12, 12) for day in DAYS]


@pytest.mark.parametrize(
    ("entity", "versions"),
    [
        ("card", {"card_000001": [1, 2, 4], "card_000002": [1, 3], "card_000003": [1]}),
        (
            "merchant",
            {"mer_000001": [1, 2, 4], "mer_000002": [1, 3], "mer_000003": [1]},
        ),
    ],
)
def test_staging_keeps_one_row_per_version_dated_the_first_day_it_was_seen(
    query: Query, entity: str, versions: dict[str, list[int]]
) -> None:
    rows = query(
        f"select {entity}_id, day(_logical_date) from stg.{entity} order by all"
    )

    assert rows == [(key, day) for key, days in versions.items() for day in days]


def test_every_row_carries_the_last_runs_time_and_the_model_that_wrote_it(
    query: Query,
) -> None:
    last_run = 1767567600.0  # 2026-01-04T23:00:00Z
    for table in (
        "stg.payment",
        "stg.card",
        "stg.merchant",
        "stg.fx_rate",
        "int.payment_fx_converted",
    ):
        stamps = query(f"select distinct epoch(_loaded_at), _source from {table}")

        assert stamps == [(last_run, f"dbt.{table}")]


def test_a_date_that_was_never_landed_fails_the_build(tmp_path: Path) -> None:
    database = tmp_path / "pay.duckdb"
    land(database, "2026-01-01")

    run = bake_build_day(database, "2026-01-02", "2026-01-02T23:00:00+00:00")

    assert run.returncode != 0
    assert "day_has_its_rates" in run.stdout + run.stderr


def test_a_run_time_without_a_zone_is_refused(tmp_path: Path) -> None:
    run = bake_build_day(tmp_path / "pay.duckdb", "2026-01-01", "2026-01-01T23:00:00")

    assert run.returncode != 0
    assert "has no zone" in run.stdout + run.stderr
