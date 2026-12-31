"""Done checks D1, D2, D4 and D5 on one run of four dates, with the state carried over after day 2; needs Docker."""

from collections.abc import Generator
from dataclasses import dataclass
from decimal import Decimal

import pytest

from tests.acceptance.checks import (
    links_outside_base,
    page_differences,
    read_page,
    recorded_rates,
    row_differences,
    total_differences,
)
from tests.acceptance.constants import (
    BASE_PATH,
    CLOSED_ROWS,
    CURRENCIES,
    CURRENT_ROWS,
    DATES,
    LAKEHOUSE_SCHEMAS,
    PAYMENTS_PER_DATE,
    POSTGRES_TABLES,
    RATE_DATES,
    TABLE_KEYS,
)
from tests.acceptance.stack import ECB_FILE, Stack, throwaway_platform

FOREVER = "timestamp '9999-12-31 00:00:00 UTC'"


@dataclass(frozen=True)
class FourDays:
    stack: Stack
    snapshots: str
    before_rerun: dict[str, str]
    after_rerun: dict[str, str]


def all_hashes(stack: Stack) -> dict[str, str]:
    return stack.lakehouse_hashes(LAKEHOUSE_SCHEMAS) | stack.postgres_hashes(
        POSTGRES_TABLES
    )


@pytest.fixture(scope="module")
def four_days() -> Generator[FourDays]:
    with throwaway_platform() as stack:
        stack.run("up")
        for day in DATES[:2]:
            stack.run("e2e", "--logical-date", day)
        stack.run("state", "push", "--label", DATES[1])
        snapshots = stack.run("state", "list")
        stack.run("down", "--volumes")
        stack.run("state", "pull")
        stack.run("up")
        for day in DATES[2:]:
            stack.run("e2e", "--logical-date", day)
        before = all_hashes(stack)
        stack.run("e2e", "--logical-date", DATES[-1])
        yield FourDays(stack, snapshots, before, all_hashes(stack))


def test_trino_shows_the_four_payment_dates_after_the_state_travelled(
    four_days: FourDays,
) -> None:
    """D1: from empty, four dates in a row, with a state push, volume delete and pull between day 2 and day 3."""
    assert f"state-d-000001-{DATES[1]}.tar.gz" in four_days.snapshots

    [dates] = four_days.stack.trino(
        "select payment_date, count(*) from pay.fact.payment group by 1"
    )

    assert dict(dates.rows) == dict.fromkeys(DATES, PAYMENTS_PER_DATE)


def test_counts_and_sums_agree_from_postgres_to_the_fact(four_days: FourDays) -> None:
    """D2: for each date and currency, the row count and `sum(amount)` are equal in Postgres, raw and fact."""
    [source] = four_days.stack.postgres(
        "select cast(created_at at time zone 'UTC' as date), currency, count(*), sum(amount)"
        " from payment group by 1, 2"
    )
    raw, fact = four_days.stack.trino(
        "select _logical_date, currency, count(*), sum(amount)"
        " from pay.raw.oltp_payments group by 1, 2",
        "select payment_date, currency, count(*), sum(amount)"
        " from pay.fact.payment group by 1, 2",
    )

    assert sum(row[2] for row in source.rows) == len(DATES) * PAYMENTS_PER_DATE
    assert total_differences("raw.oltp_payments", source.rows, raw.rows) == []
    assert total_differences("fact.payment", source.rows, fact.rows) == []


def test_every_payment_is_the_same_from_postgres_to_the_fact(
    four_days: FourDays,
) -> None:
    """D2: each payment's columns are equal in Postgres, raw, stg and fact."""
    columns = "payment_id, amount, currency, status, decline_reason"
    ids = "card_id, merchant_id"
    [source] = four_days.stack.postgres(
        f"select {columns}, to_char(created_at at time zone 'UTC',"
        f" 'YYYY-MM-DD HH24:MI:SS.US'), {ids} from payment"
    )
    created_at = "cast(cast(created_at at time zone 'UTC' as timestamp(6)) as varchar)"
    raw, stg, fact = four_days.stack.trino(
        f"select {columns}, {created_at}, {ids} from pay.raw.oltp_payments",
        f"select {columns}, {created_at}, {ids} from pay.stg.payment",
        f"select {columns}, {created_at} from pay.fact.payment",
    )
    without_ids = [row[:-2] for row in source.rows]

    assert row_differences("raw.oltp_payments", source.rows, raw.rows)[:3] == []
    assert row_differences("stg.payment", source.rows, stg.rows)[:3] == []
    assert row_differences("fact.payment", without_ids, fact.rows)[:3] == []


def test_running_the_last_date_again_changes_no_table(four_days: FourDays) -> None:
    """D2: a second run of 2026-01-04 changes no table's content hash."""
    assert four_days.after_rerun == four_days.before_rerun


def rule_breakers() -> dict[str, str]:
    """For each of the spec's "dbt tests", SQL that returns the rows that break it."""
    queries = {}
    for table, key in TABLE_KEYS.items():
        schema, name = table.split(".")
        columns = ", ".join(key)
        nulls = " or ".join(f"{column} is null" for column in key)
        queries[f"{table} key"] = (
            f'select {columns} from pay."{schema}"."{name}"'
            f" group by {columns} having count(*) > 1 or {nulls}"
        )
    for entity in CURRENT_ROWS:
        dim, sk = f"pay.dim.{entity}", f"{entity}_sk"
        queries[f"one current {entity}"] = (
            f"select {entity}_id from {dim} group by 1 having count_if(is_current) <> 1"
        )
        queries[f"{entity} intervals overlap"] = (
            f"select a.{entity}_id from {dim} a join {dim} b"
            f" on a.{entity}_id = b.{entity}_id and a.{sk} < b.{sk}"
            f" and a.valid_from < coalesce(b.valid_to, {FOREVER})"
            f" and b.valid_from < coalesce(a.valid_to, {FOREVER})"
        )
        queries[f"fact to the {entity} valid at the payment"] = (
            "select f.payment_id from pay.fact.payment f"
            " join pay.stg.payment p on p.payment_id = f.payment_id"
            f" left join {dim} d on d.{sk} = f.{sk}"
            f" and d.{entity}_id = p.{entity}_id and d.valid_from <= p.created_at"
            " and (d.valid_to is null or p.created_at < d.valid_to)"
            f" where d.{sk} is null"
        )
    currencies = ", ".join(f"'{currency}'" for currency in CURRENCIES)
    queries["payment values"] = (
        "select payment_id from pay.fact.payment"
        f" where coalesce(currency, '') not in ({currencies})"
        " or coalesce(status, '') not in ('approved', 'declined')"
        " or decline_reason not in ('card_blocked', 'insufficient_funds')"
        " or (status = 'approved') <> (decline_reason is null)"
    )
    queries["card values"] = (
        "select card_id from pay.dim.card"
        " where coalesce(brand, '') not in ('visa', 'mastercard')"
        " or coalesce(status, '') not in ('active', 'blocked')"
    )
    queries["merchant values"] = (
        "select merchant_id from pay.dim.merchant"
        " where coalesce(risk_category, '') not in ('low', 'medium', 'high')"
    )
    queries["fact rows equal stg rows"] = (
        "select 1 where (select count(*) from pay.fact.payment)"
        " <> (select count(*) from pay.stg.payment)"
    )
    queries["rate not after the payment"] = (
        "select payment_id from pay.fact.payment where fx_rate_date > payment_date"
    )
    queries["rate equals the staged rate"] = (
        "select f.payment_id from pay.fact.payment f left join pay.stg.fx_rate r"
        " on r._logical_date = f.payment_date and r.currency = f.currency"
        " where f.units_per_eur is distinct from r.units_per_eur"
    )
    queries["amount in euros"] = (
        "select payment_id from pay.fact.payment where amount_eur is distinct from"
        " cast(round(cast(amount as double) / cast(units_per_eur as double), 2)"
        " as decimal(14, 2))"
    )
    measures = ("day", "risk", "n", "approved", "declined", "total", "paid")
    names = ", ".join(measures)
    in_fact, in_mart = (", ".join(f"{t}.{m}" for m in measures) for t in "fm")
    queries["mart equals the fact by date and risk"] = (
        "select * from (select p.payment_date, d.risk_category, count(*),"
        " count_if(p.status = 'approved'), count_if(p.status = 'declined'),"
        " sum(p.amount_eur),"
        " coalesce(sum(p.amount_eur) filter (where p.status = 'approved'), 0)"
        " from pay.fact.payment p"
        " join pay.dim.merchant d on d.merchant_sk = p.merchant_sk"
        f" group by 1, 2) f ({names})"
        " full join (select payment_date, risk_category, payment_count, approved_count,"
        " declined_count, amount_eur, approved_amount_eur from pay.mart.payment_daily)"
        f" m ({names}) on f.day = m.day and f.risk = m.risk"
        f" where row({in_fact}) is distinct from row({in_mart})"
    )
    return queries


def test_the_dbt_tests_rules_hold(four_days: FourDays) -> None:
    """D4: the tests listed under "dbt tests" hold, asked again from outside dbt."""
    queries = rule_breakers()

    results = four_days.stack.trino(*queries.values())

    broken = {
        rule: table.rows[:3]
        for rule, table in zip(queries, results, strict=True)
        if table.rows
    }
    assert broken == {}


def test_each_history_holds_three_closed_rows(four_days: FourDays) -> None:
    """D4: after day 4, `dim.card` and `dim.merchant` each hold exactly 3 closed rows."""
    for entity, current in CURRENT_ROWS.items():
        [counts] = four_days.stack.trino(
            "select count_if(valid_to is not null), count_if(is_current)"
            f" from pay.dim.{entity}"
        )

        assert counts.rows == [[CLOSED_ROWS, current]], entity


def test_holidays_and_weekends_use_the_previous_rate(four_days: FourDays) -> None:
    """D4: 01-01 uses the rates of 2025-12-31; 01-02, 01-03 and 01-04 use those of 2026-01-02, as recorded."""
    rates = recorded_rates(ECB_FILE.read_text())
    staged, used = four_days.stack.trino(
        "select _logical_date, currency, rate_date from pay.stg.fx_rate",
        "select distinct payment_date, currency, fx_rate_date, units_per_eur"
        " from pay.fact.payment",
    )

    assert sorted(staged.rows) == sorted(
        [day, currency, RATE_DATES[day]] for day in DATES for currency in CURRENCIES
    )
    assert sorted((*row[:3], Decimal(row[3])) for row in used.rows) == sorted(
        (
            day,
            currency,
            RATE_DATES[day],
            Decimal(1) if currency == "EUR" else rates[currency, RATE_DATES[day]],
        )
        for day in DATES
        for currency in CURRENCIES
    )


def test_the_page_shows_the_mart_under_the_base_path(four_days: FourDays) -> None:
    """D5: the built HTML's numbers equal a query on `mart.payment_daily`, and absolute links start with the base path."""
    [mart] = four_days.stack.trino(
        "select payment_date, risk_category, payment_count, amount_eur"
        " from pay.mart.payment_daily"
    )
    page = read_page(four_days.stack.page_html())

    assert {row[0] for row in mart.rows} == set(DATES)
    assert page_differences(page, mart.rows) == []
    assert links_outside_base(page.links, BASE_PATH) == []
