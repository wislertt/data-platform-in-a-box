import os
import signal
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from tests.acceptance.checks import (
    DayRun,
    Rows,
    archive_limit_bytes,
    content_hash,
    growth_breaches,
    links_outside_base,
    long_run_dates,
    memory_breaches,
    page_differences,
    progress_line,
    read_page,
    recorded_rates,
    row_differences,
    run_days,
    total_differences,
)
from tests.acceptance.stack import ECB_FILE
from tests.helpers import run_bake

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


def test_the_long_run_takes_the_dates_from_2026_01_01() -> None:
    assert long_run_dates(3) == ("2026-01-01", "2026-01-02", "2026-01-03")
    assert long_run_dates(30)[-1] == "2026-01-30"


@pytest.mark.parametrize("days", [0, 31])
def test_a_number_of_days_outside_1_to_30_is_refused(days: int) -> None:
    with pytest.raises(ValueError, match="1 to 30"):
        long_run_dates(days)


@pytest.mark.parametrize(("days", "limit"), [(10, 42_000_000), (30, 90_000_000)])
def test_the_archive_limit_grows_with_the_number_of_days(days: int, limit: int) -> None:
    assert archive_limit_bytes(days) == limit


@pytest.mark.parametrize(
    ("size", "shown"), [(29_400_000, "29 MB"), (None, "no archive")]
)
def test_the_progress_line_of_a_day(size: int | None, shown: str) -> None:
    line = progress_line(12, 30, "2026-01-12", 160.4, size)

    assert line == f"day 12/30: 2026-01-12, 160 s, {shown}"


DATES_OF_FOUR = ("2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04")


def ran(third: DayRun) -> tuple[list[str], list[str]]:
    """The dates `run_days` starts when the third day ends as `third`, and its breaches."""
    started: list[str] = []

    def run_day(number: int, day: str) -> DayRun:
        started.append(day)
        return third if number == 3 else DayRun(300.0, 1_000)

    _, breaches = run_days(
        DATES_OF_FOUR, run_day, archive_limit=1_000, seconds_limit=300
    )
    return started, breaches


def test_days_at_the_limits_all_run() -> None:
    assert ran(DayRun(300.0, 1_000)) == (list(DATES_OF_FOUR), [])


@pytest.mark.parametrize(
    ("third", "breach"),
    [
        (DayRun(300.1, 1_000), "day 3 (2026-01-03) took 300.1 s, over 300 s"),
        (
            DayRun(100.0, 1_001),
            "day 3 (2026-01-03) left an archive of 1001 bytes, over 1000",
        ),
    ],
    ids=["slow", "archive too big"],
)
def test_the_run_stops_at_the_first_day_over_a_limit_and_names_it(
    third: DayRun, breach: str
) -> None:
    assert ran(third) == (list(DATES_OF_FOUR[:3]), [breach])


def seconds(*days: float) -> list[DayRun]:
    return [DayRun(x, 1_000) for x in days]


@pytest.mark.parametrize("total", [10, 30])
def test_days_that_slow_down_past_the_growth_limit_are_reported(total: int) -> None:
    early = [100.0] * (total - 5)

    assert growth_breaches(seconds(*early, *[150.0] * 5), 1.5) == []
    assert len(growth_breaches(seconds(*early, *[151.0] * 5), 1.5)) == 1


def test_growth_is_not_judged_below_10_days() -> None:
    assert growth_breaches(seconds(*[100.0] * 4, *[900.0] * 5), 1.5) == []


def hanging_bake(folder: Path, orphaned: bool = False) -> tuple[str, Path]:
    """A `bake` that hangs with a child in a session of its own, as `ctx.run` starts one, orphaned or not: the PATH that finds it, and the file the child's process id goes to."""
    child = folder / "child"
    sleeper = folder / "sleeper.py"
    sleeper.write_text(
        "import os, pathlib, sys\n"
        "os.setsid()\n"
        "child = pathlib.Path(sys.argv[1])\n"
        'new = child.with_name("child.new")\n'
        "new.write_text(str(os.getpid()))\n"
        "new.rename(child)\n"
        'os.execlp("sleep", "sleep", "60")\n'
    )
    start = f'"{sys.executable}" "{sleeper}" "{child}" &'
    fake = folder / "bake"
    fake.write_text(
        f"#!/bin/sh\necho started\n{f'({start})' if orphaned else start}\nsleep 60\n"
    )
    fake.chmod(0o755)
    return f"{folder}{os.pathsep}{os.environ['PATH']}", child


def assert_ends(process_id: int) -> None:
    with pytest.raises(ProcessLookupError):
        for _ in range(100):
            os.kill(process_id, 0)
            time.sleep(0.1)


def test_a_command_that_hangs_is_killed_with_its_children(tmp_path: Path) -> None:
    path, child = hanging_bake(tmp_path)

    began = time.monotonic()
    code, output = run_bake("e2e", env={"PATH": path}, time_limit=1)

    assert time.monotonic() - began < 30
    assert code != 0
    assert "started" in output
    assert "bake e2e did not end within 1 s" in output
    assert_ends(int(child.read_text()))


def test_a_process_the_kill_misses_does_not_hang_the_caller(tmp_path: Path) -> None:
    path, child = hanging_bake(tmp_path, orphaned=True)

    began = time.monotonic()
    try:
        code, output = run_bake("e2e", env={"PATH": path}, time_limit=1)
    finally:
        os.kill(int(child.read_text()), signal.SIGKILL)

    assert time.monotonic() - began < 30
    assert code != 0
    assert "started" in output
    assert "bake e2e did not end within 1 s" in output


def test_an_interrupt_kills_a_time_limited_command_with_its_children(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, child = hanging_bake(tmp_path)

    communicate = subprocess.Popen.communicate

    def interrupted(process: subprocess.Popen[str], *args: Any, **kwargs: Any) -> Any:
        if process.args[0] != "bake":  # ty: ignore[not-subscriptable]
            return communicate(process, *args, **kwargs)
        while not child.exists():
            time.sleep(0.01)
        raise KeyboardInterrupt

    monkeypatch.setattr(subprocess.Popen, "communicate", interrupted)
    with pytest.raises(KeyboardInterrupt):
        run_bake("e2e", env={"PATH": path}, time_limit=60)

    assert_ends(int(child.read_text()))
