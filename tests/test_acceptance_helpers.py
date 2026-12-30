from decimal import Decimal
from typing import Any

import pytest

from tests.acceptance.checks import (
    DayRun,
    Rows,
    content_hash,
    links_outside_base,
    long_run_breaches,
    memory_breaches,
    page_differences,
    read_page,
    recorded_rates,
    row_differences,
    total_differences,
)
from tests.acceptance.stack import ECB_FILE

COLUMNS = ["payment_id", "amount", "_loaded_at"]
ROWS = [["pay_1", "1.00", "2026-01-01 10:00"], ["pay_2", "2.50", "2026-01-01 10:00"]]
# `shasum -a 256` of the two sorted JSON lines, written by hand
ROWS_HASH = "b5f8122ec5a01df0a31caf2f76cc0770ec0f020d8bb64b3de3ecd21933b6f629"


def test_content_hash_is_the_sha256_of_the_sorted_json_lines() -> None:
    assert content_hash(COLUMNS, ROWS[::-1]) == ROWS_HASH


def test_content_hash_ignores_a_changed_loaded_at_and_the_column_order() -> None:
    reloaded = [["2027-05-05 00:00", amount, key] for key, amount, _ in ROWS]

    assert content_hash(["_loaded_at", "amount", "payment_id"], reloaded) == ROWS_HASH


def test_content_hash_changes_with_one_row_missing_or_one_amount_off() -> None:
    off = [ROWS[0], ["pay_2", "2.51", "2026-01-01 10:00"]]

    assert content_hash(COLUMNS, ROWS[:1]) != ROWS_HASH
    assert content_hash(COLUMNS, off) != ROWS_HASH


TOTALS = [
    ["2026-01-01", "EUR", 2, "10.00"],
    ["2026-01-01", "USD", 1, "5.25"],
]


def test_equal_totals_in_any_order_have_no_differences() -> None:
    assert total_differences("raw", TOTALS, TOTALS[::-1]) == []


@pytest.mark.parametrize(
    "actual",
    [
        [["2026-01-01", "EUR", 1, "10.00"], TOTALS[1]],
        [["2026-01-01", "EUR", 2, "10.01"], TOTALS[1]],
        TOTALS[:1],
        [*TOTALS, ["2026-01-02", "EUR", 1, "1.00"]],
    ],
    ids=["one row missing", "amount off by 0.01", "currency missing", "extra day"],
)
def test_a_difference_in_totals_is_named_with_the_table(actual: Rows) -> None:
    differences = total_differences("raw", TOTALS, actual)

    assert len(differences) == 1
    assert differences[0].startswith("raw 2026-01-0")


PAYMENTS = [["pay_1", "1.00", None], ["pay_2", "2.50", "card_blocked"]]


def test_equal_rows_in_any_order_have_no_differences() -> None:
    assert row_differences("raw", PAYMENTS, PAYMENTS[::-1]) == []


@pytest.mark.parametrize(
    ("actual", "differences"),
    [
        (PAYMENTS[:1], 1),
        ([*PAYMENTS, PAYMENTS[1]], 1),
        ([PAYMENTS[0], ["pay_2", "2.51", "card_blocked"]], 2),
        ([PAYMENTS[0], ["pay_2", "2.50", None]], 2),
    ],
    ids=["row missing", "row twice", "amount off by 0.01", "value lost"],
)
def test_each_row_that_differs_is_named_with_the_table(
    actual: Rows, differences: int
) -> None:
    found = row_differences("raw", PAYMENTS, actual)

    assert len(found) == differences
    assert all(line.startswith("raw ") for line in found)


def test_the_recorded_rates_are_read_by_currency_and_date() -> None:
    rates = recorded_rates(ECB_FILE.read_text())

    assert rates["USD", "2025-12-31"] == Decimal("1.1750")
    assert rates["USD", "2026-01-02"] == Decimal("1.1721")
    assert rates["GBP", "2026-01-02"] == Decimal("0.8719")
    assert rates["CHF", "2026-01-02"] == Decimal("0.9296")
    assert rates["JPY", "2026-01-02"] == Decimal("183.94")
    assert ("USD", "2026-01-01") not in rates


HTML = """<html><head><link rel="icon" href="/base/d/favicon.svg"></head><body>
<p><b data-testid="last-logical-date">2026-01-02</b></p>
<p data-testid="total-payments">
  <span>3</span></p>
<p data-testid="total-amount-eur">15.25</p>
<table><tr data-testid="risk-2026-01-01-low" data-payment-count="2" data-amount-eur="10.00"></tr>
<tr data-testid="risk-2026-01-02-high" data-payment-count="1" data-amount-eur="5.25"></tr></table>
<a href="https://example.org/x">out</a><a href="other.html">near</a>
</body></html>"""
MART = [["2026-01-01", "low", 2, "10.00"], ["2026-01-02", "high", 1, "5.25"]]


def test_the_page_that_shows_the_mart_has_no_differences() -> None:
    assert page_differences(read_page(HTML), MART) == []


@pytest.mark.parametrize(
    ("shown", "instead"),
    [
        ('data-amount-eur="10.00"', 'data-amount-eur="10.01"'),
        ('data-payment-count="2"', 'data-payment-count="3"'),
        ('data-testid="risk-2026-01-02-high"', 'data-testid="other"'),
        (">15.25<", ">15.26<"),
        (">15.25<", ">1,015.25<"),
        ("<span>3</span>", "<span>4</span>"),
        (">2026-01-02<", ">2026-01-01<"),
    ],
)
def test_a_page_that_differs_from_the_mart_is_reported(
    shown: str, instead: str
) -> None:
    assert shown in HTML

    assert page_differences(read_page(HTML.replace(shown, instead)), MART)


def test_only_absolute_links_must_start_with_the_base_path() -> None:
    page = read_page(HTML)

    assert links_outside_base(page.links, "/base/d/") == []
    assert links_outside_base(page.links, "/base/n/") == ["/base/d/favicon.svg"]


def test_a_page_with_no_absolute_link_fails_the_base_path_check() -> None:
    assert links_outside_base(["other.html"], "/base/d/")


REPORT = {"total_peak_bytes": 900, "containers": {"store": 300, "trino": 700}}


def test_a_memory_report_under_the_limit_has_no_breaches() -> None:
    assert memory_breaches(REPORT, limit=901, services={"trino"}) == []


@pytest.mark.parametrize(
    ("report", "limit", "services"),
    [
        (REPORT, 900, {"trino"}),
        (REPORT, 901, {"spark"}),
        ({**REPORT, "total_peak_bytes": 699}, 901, {"trino"}),
        ({"total_peak_bytes": 0, "containers": {}}, 901, set()),
    ],
    ids=["at the limit", "service not sampled", "sum below one peak", "no samples"],
)
def test_a_memory_report_that_proves_nothing_or_is_too_big_is_reported(
    report: dict[str, Any], limit: int, services: set[str]
) -> None:
    assert memory_breaches(report, limit=limit, services=services)


def thirty_days(**changed: DayRun) -> list[DayRun]:
    return [changed.get(f"day{n}", DayRun(100.0, 1_000)) for n in range(1, 31)]


def breaches(days: list[DayRun]) -> list[str]:
    return long_run_breaches(
        days, archive_limit=1_000, seconds_limit=300, growth_limit=1.5
    )


def test_thirty_days_at_the_limits_have_no_breaches() -> None:
    late = {f"day{n}": DayRun(150.0, 1_000) for n in range(26, 31)}

    assert breaches(thirty_days(**late)) == []
    assert breaches(thirty_days(day12=DayRun(300.0, 1_000))) == []


@pytest.mark.parametrize(
    "days",
    [
        thirty_days(day30=DayRun(100.0, 1_001)),
        thirty_days(day12=DayRun(300.1, 1_000)),
        thirty_days(**{f"day{n}": DayRun(151.0, 1_000) for n in range(26, 31)}),
        thirty_days()[:29],
    ],
    ids=["archive too big", "one slow day", "days slow down", "a day missing"],
)
def test_a_thirty_day_run_over_a_limit_is_reported(days: list[DayRun]) -> None:
    assert len(breaches(days)) == 1
