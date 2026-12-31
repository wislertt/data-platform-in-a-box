import os
import shutil
import subprocess
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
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

HISTORIES = ("dim.card_history", "dim.merchant_history")
REBUILT = (
    "stg.payment",
    "stg.card",
    "stg.merchant",
    "stg.fx_rate",
    "int.payment_fx_converted",
    "dim.card",
    "dim.merchant",
    "fact.payment",
    "mart.payment_daily",
)
PUBLISHED = (
    *HISTORIES,
    "dim.card",
    "dim.merchant",
    "fact.payment",
    "mart.payment_daily",
)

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


def build(database: Path, day: str, loaded_at: str) -> None:
    run = bake_build_day(database, day, loaded_at)
    assert run.returncode == 0, run.stdout + run.stderr


def build_days(database: Path, hour: int = 23) -> None:
    """Run the four dates in a row, as the chain runs them."""
    for day in DAYS:
        land(database, day)
        build(database, day, f"{day}T{hour}:00:00+00:00")


def reader(database: Path) -> Query:
    def rows(sql: str) -> list[tuple]:
        with duckdb.connect(database, read_only=True) as connection:
            return connection.execute(sql).fetchall()

    return rows


def contents(query: Query, tables: tuple[str, ...]) -> dict[str, list[tuple]]:
    """Each table's rows in a fixed order, without `_loaded_at`."""
    return {
        table: query(f"select * exclude (_loaded_at) from {table} order by all")
        for table in tables
    }


@pytest.fixture(scope="module")
def warehouse(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The warehouse file after the four dates."""
    database = tmp_path_factory.mktemp("warehouse") / "pay.duckdb"
    build_days(database)
    return database


@pytest.fixture(scope="module")
def query(warehouse: Path) -> Query:
    return reader(warehouse)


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
    for table in REBUILT:
        stamps = query(f"select distinct epoch(_loaded_at), _source from {table}")

        assert stamps == [(last_run, f"dbt.{table}")]


@pytest.mark.parametrize("entity", ["card", "merchant"])
def test_a_history_row_keeps_the_run_that_first_saw_its_version(
    query: Query, entity: str
) -> None:
    rows = query(
        "select distinct day(_logical_date), day(_loaded_at at time zone 'UTC'), _source,"
        " _logical_date = cast(valid_from at time zone 'UTC' as date)"
        f" from dim.{entity}_history order by all"
    )

    source = f"dbt.dim.{entity}_history"
    # the first versions date from 2025-12-31 and were first seen on 01-01
    assert rows == [
        (2, 2, source, True),
        (3, 3, source, True),
        (4, 4, source, True),
        (31, 1, source, True),
    ]


@pytest.mark.parametrize("entity", ["card", "merchant"])
def test_after_four_days_each_dimension_has_three_closed_rows(
    query: Query, entity: str
) -> None:
    counts = query(
        "select count(*) filter (where valid_to is not null),"
        f" count(*) filter (where is_current) from dim.{entity}"
    )

    assert counts == [(3, 3)]


@pytest.mark.parametrize(
    ("payment_id", "card_status", "risk_category"),
    [
        # 23:59:59.999999Z the day before a change, then 00:00:00Z on the day of it
        ("pay_20260101_000012", "active", "low"),
        ("pay_20260102_000001", "blocked", "medium"),
        ("pay_20260102_000012", "active", "medium"),
        ("pay_20260103_000001", "blocked", "high"),
        ("pay_20260103_000012", "blocked", "medium"),
        ("pay_20260104_000001", "active", "high"),
    ],
)
def test_a_payment_joins_the_versions_valid_when_it_was_created(
    query: Query, payment_id: str, card_status: str, risk_category: str
) -> None:
    joined = query(
        "select card.status, merchant.risk_category from fact.payment as payment"
        " join dim.card as card using (card_sk)"
        " join dim.merchant as merchant using (merchant_sk)"
        f" where payment.payment_id = '{payment_id}'"
    )

    assert joined == [(card_status, risk_category)]


def test_a_payment_row_holds_what_the_source_and_the_rates_say(query: Query) -> None:
    rows = query(
        "select payment.* exclude (card_sk, merchant_sk, _loaded_at, _source)"
        " replace (payment.created_at at time zone 'UTC' as created_at),"
        " card.card_id, card.valid_from at time zone 'UTC',"
        " merchant.merchant_id, merchant.valid_from at time zone 'UTC'"
        " from fact.payment as payment"
        " join dim.card as card using (card_sk)"
        " join dim.merchant as merchant using (merchant_sk)"
        " where payment_id in"
        " ('pay_20260101_000005', 'pay_20260102_000001', 'pay_20260103_000012')"
        " order by payment_id"
    )

    assert rows == [
        (
            "pay_20260101_000005",
            date(2026, 1, 1),
            Decimal("1800.00"),
            "JPY",
            Decimal("9.78"),
            Decimal("184.09"),
            date(2025, 12, 31),
            "approved",
            None,
            datetime(2026, 1, 1, 11, 28),
            date(2026, 1, 1),
            "card_000002",
            datetime(2025, 12, 31),
            "mer_000003",
            datetime(2025, 12, 31),
        ),
        (
            "pay_20260102_000001",
            date(2026, 1, 2),
            Decimal("12.50"),
            "USD",
            Decimal("10.66"),
            Decimal("1.1721"),
            date(2026, 1, 2),
            "declined",
            "card_blocked",
            datetime(2026, 1, 2),
            date(2026, 1, 2),
            "card_000001",
            datetime(2026, 1, 2),
            "mer_000001",
            datetime(2026, 1, 2),
        ),
        (
            "pay_20260103_000012",
            date(2026, 1, 3),
            Decimal("64.20"),
            "CHF",
            Decimal("69.06"),
            Decimal("0.9296"),
            date(2026, 1, 2),
            "declined",
            "card_blocked",
            datetime(2026, 1, 3, 23, 59, 59, 999999),
            date(2026, 1, 3),
            "card_000001",
            datetime(2026, 1, 2),
            "mer_000001",
            datetime(2026, 1, 2),
        ),
    ]


@pytest.mark.parametrize(
    ("entity", "versions"),
    [
        (
            "card",
            [
                ("card_000001", "cus_000001", "visa", "4242", "active"),
                ("card_000001", "cus_000001", "visa", "4242", "blocked"),
                ("card_000001", "cus_000001", "visa", "4242", "active"),
                ("card_000002", "cus_000002", "mastercard", "5100", "active"),
                ("card_000002", "cus_000002", "mastercard", "5100", "blocked"),
                ("card_000003", "cus_000003", "visa", "0007", "active"),
            ],
        ),
        (
            "merchant",
            [
                ("mer_000001", "Merchant 1", "low", "TH", "Asia/Bangkok"),
                ("mer_000001", "Merchant 1", "medium", "TH", "Asia/Bangkok"),
                ("mer_000001", "Merchant 1", "high", "TH", "Asia/Bangkok"),
                ("mer_000002", "Merchant 2", "medium", "DE", "Europe/Berlin"),
                ("mer_000002", "Merchant 2", "high", "DE", "Europe/Berlin"),
                ("mer_000003", "Merchant 3", "high", "US", "America/New_York"),
            ],
        ),
    ],
)
def test_a_dimension_holds_every_version_with_its_interval(
    query: Query, entity: str, versions: list[tuple]
) -> None:
    rows = query(
        f"select * exclude ({entity}_sk, _loaded_at, _source)"
        " replace (valid_from at time zone 'UTC' as valid_from,"
        " valid_to at time zone 'UTC' as valid_to)"
        f" from dim.{entity} order by {entity}_id, valid_from"
    )

    start = datetime(2025, 12, 31)
    second, third, fourth = (datetime(2026, 1, day) for day in (2, 3, 4))
    intervals = [
        (start, second, False, date(2025, 12, 31)),
        (second, fourth, False, date(2026, 1, 2)),
        (fourth, None, True, date(2026, 1, 4)),
        (start, third, False, date(2025, 12, 31)),
        (third, None, True, date(2026, 1, 3)),
        (start, None, True, date(2025, 12, 31)),
    ]
    assert rows == [
        version + interval
        for version, interval in zip(versions, intervals, strict=True)
    ]


def test_the_mart_keeps_a_merchants_old_risk_category_for_earlier_payments(
    query: Query,
) -> None:
    first_day = query(
        "select * exclude (_loaded_at, _source) from mart.payment_daily"
        " where payment_date = date '2026-01-01' order by risk_category"
    )

    day = date(2026, 1, 1)
    # mer_000001 was low on 01-01 and is high after day 4
    assert first_day == [
        (day, "high", 3, 3, 0, Decimal("57.32"), Decimal("57.32"), day),
        (day, "low", 5, 4, 1, Decimal("91.17"), Decimal("90.18"), day),
        (day, "medium", 4, 4, 0, Decimal("498.00"), Decimal("498.00"), day),
    ]


def test_the_mart_sums_every_attempt_apart_from_the_approved_ones(
    query: Query,
) -> None:
    rows = query(
        "select * exclude (_loaded_at, _source) from mart.payment_daily"
        " where payment_date = date '2026-01-02' and risk_category = 'high'"
    )

    day = date(2026, 1, 2)
    # 8.60 and 18.00 approved, 51.73 declined
    assert rows == [(day, "high", 3, 2, 1, Decimal("78.33"), Decimal("26.60"), day)]


def test_building_a_date_again_changes_nothing_but_loaded_at(
    warehouse: Path, query: Query, tmp_path: Path
) -> None:
    again = tmp_path / "pay.duckdb"
    shutil.copy(warehouse, again)
    tables = (*HISTORIES, *REBUILT)
    before = contents(query, tables)

    for day in ("2026-01-04", "2026-01-02"):
        build(again, day, "2026-02-01T12:00:00+00:00")

        assert contents(reader(again), tables) == before


def test_two_fresh_builds_give_the_same_dim_fact_and_mart(
    query: Query, tmp_path: Path
) -> None:
    other = tmp_path / "pay.duckdb"
    build_days(other, hour=22)

    assert contents(reader(other), PUBLISHED) == contents(query, PUBLISHED)


def test_a_version_no_build_saw_fails_until_the_histories_are_built_again(
    query: Query, tmp_path: Path
) -> None:
    database = tmp_path / "pay.duckdb"
    land(database, "2026-01-01")
    build(database, "2026-01-01", "2026-01-01T23:00:00+00:00")
    for day in DAYS[1:]:
        land(database, day)

    # card_000001 and mer_000001 changed on 01-02 and again on 01-04
    run = bake_build_day(database, "2026-01-04", "2026-01-04T23:00:00+00:00")

    assert run.returncode != 0
    assert "history_has_every_stg_version" in run.stdout + run.stderr

    with duckdb.connect(database) as connection:
        for table in HISTORIES:
            connection.execute(f"drop table {table}")
    for day in DAYS:
        build(database, day, "2026-02-01T12:00:00+00:00")

    assert contents(reader(database), PUBLISHED) == contents(query, PUBLISHED)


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
