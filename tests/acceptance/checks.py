"""The done checks' pure parts: nothing here runs a command."""

import csv
import hashlib
import json
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from html.parser import HTMLParser
from statistics import mean
from typing import Any

from tests.acceptance.constants import (
    ARCHIVE_BASE_BYTES,
    ARCHIVE_BYTES_PER_DAY,
    GROWTH_FROM_DAYS,
    LONG_RUN_DAYS,
)

Rows = Sequence[Sequence[object]]


def content_hash(columns: Sequence[str], rows: Rows) -> str:
    """SHA-256 of the rows as sorted JSON lines, with every column except `_loaded_at`."""
    lines = sorted(
        json.dumps(
            {k: v for k, v in zip(columns, row, strict=True) if k != "_loaded_at"},
            sort_keys=True,
            separators=(",", ":"),
        )
        for row in rows
    )
    return hashlib.sha256("".join(f"{line}\n" for line in lines).encode()).hexdigest()


def recorded_rates(ecb_csv: str) -> dict[tuple[str, str], Decimal]:
    """Units per euro by currency and rate date, from an ECB response."""
    return {
        (row["CURRENCY"], row["TIME_PERIOD"]): Decimal(row["OBS_VALUE"])
        for row in csv.DictReader(ecb_csv.splitlines())
    }


def total_differences(table: str, expected: Rows, actual: Rows) -> list[str]:
    """Each date and currency whose row count or amount sum differs, from `[date, currency, count, sum]` rows."""

    def keyed(rows: Rows) -> dict[tuple[str, str], tuple[int, Decimal]]:
        return {
            (str(day), str(currency)): (int(str(count)), Decimal(str(total)))
            for day, currency, count, total in rows
        }

    want, got = keyed(expected), keyed(actual)
    return [
        f"{table} {day} {currency}: (rows, sum) is {got.get((day, currency))},"
        f" not {want.get((day, currency))}"
        for day, currency in sorted(want.keys() | got.keys())
        if want.get((day, currency)) != got.get((day, currency))
    ]


def row_differences(table: str, expected: Rows, actual: Rows) -> list[str]:
    """Each row that is missing from `actual`, or that it holds without being expected."""
    want, got = (Counter(tuple(row) for row in rows) for rows in (expected, actual))
    return [f"{table} lacks {row}" for row in (want - got).elements()] + [
        f"{table} has unexpected {row}" for row in (got - want).elements()
    ]


@dataclass
class Page:
    """What the built page shows: text by test id, each risk row's two numbers, and its links."""

    values: dict[str, str] = field(default_factory=dict)
    risk_rows: dict[str, tuple[str | None, str | None]] = field(default_factory=dict)
    links: list[str] = field(default_factory=list)


class _PageReader(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.page = Page()
        self._test_id: str | None = None
        self._tag = ""
        self._depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        found = dict(attrs)
        self.page.links += [v for k, v in attrs if k in ("href", "src") and v]
        test_id = found.get("data-testid")
        if test_id and test_id.startswith("risk-"):
            numbers = found.get("data-payment-count"), found.get("data-amount-eur")
            self.page.risk_rows[test_id] = numbers
        elif test_id:
            self._test_id, self._tag, self._depth = test_id, tag, 0
            self.page.values[test_id] = ""
        if self._test_id and tag == self._tag:
            self._depth += 1

    def handle_data(self, data: str) -> None:
        if self._test_id:
            self.page.values[self._test_id] += data.strip()

    def handle_endtag(self, tag: str) -> None:
        if self._test_id and tag == self._tag:
            self._depth -= 1
            if not self._depth:
                self._test_id = None


def read_page(html: str) -> Page:
    reader = _PageReader()
    reader.feed(html)
    return reader.page


def page_differences(page: Page, mart: Rows) -> list[str]:
    """Where the page differs from `[payment_date, risk_category, payment_count, amount_eur]` rows of the mart."""
    if not mart:
        return ["the mart has no rows"]
    counts = [int(str(row[2])) for row in mart]
    amounts = [Decimal(str(row[3])) for row in mart]
    values = {
        "last-logical-date": max(str(row[0]) for row in mart),
        "total-payments": str(sum(counts)),
        "total-amount-eur": f"{sum(amounts, Decimal()):.2f}",
    }
    risk_rows = {
        f"risk-{day}-{risk}": (str(count), f"{amount:.2f}")
        for (day, risk, *_), count, amount in zip(mart, counts, amounts, strict=True)
    }
    differences = [
        f"{test_id}: the page shows {page.values.get(test_id)!r}, not {value!r}"
        for test_id, value in values.items()
        if page.values.get(test_id) != value
    ]
    return differences + [
        f"{test_id}: the page shows {page.risk_rows.get(test_id)}, not {risk_rows.get(test_id)}"
        for test_id in sorted(risk_rows.keys() | page.risk_rows.keys())
        if page.risk_rows.get(test_id) != risk_rows.get(test_id)
    ]


def links_outside_base(links: Sequence[str], base: str) -> list[str]:
    """The absolute links that do not start with `base`; no absolute link at all is reported too."""
    absolute = [x for x in links if x.startswith("/") and not x.startswith("//")]
    if not absolute:
        return ["the page has no absolute link"]
    return [link for link in absolute if not link.startswith(base)]


def memory_breaches(
    report: dict[str, Any], *, limit: int, services: set[str]
) -> list[str]:
    """Why a `bake measure` report does not show a stage under `limit`, with each of `services` sampled."""
    total, containers = report["total_peak_bytes"], report["containers"]
    breaches = [f"no sample of {name}" for name in sorted(services - containers.keys())]
    if total >= limit:
        breaches.append(f"peak of {total} bytes is not under {limit}")
    if total <= 0 or total < max(containers.values(), default=0):
        breaches.append(f"a total of {total} bytes cannot be the containers' sum")
    return breaches


@dataclass(frozen=True)
class DayRun:
    seconds: float
    archive_bytes: int


def long_run_dates(days: int) -> tuple[str, ...]:
    """The logical dates of a long run of `days` days."""
    if not 1 <= days <= LONG_RUN_DAYS:
        raise ValueError(f"a long run takes 1 to {LONG_RUN_DAYS} days, not {days}")
    first = date(2026, 1, 1)
    return tuple((first + timedelta(n)).isoformat() for n in range(days))


def archive_limit_bytes(days: int) -> int:
    """The largest state archive a long run of `days` days may leave."""
    return ARCHIVE_BASE_BYTES + days * ARCHIVE_BYTES_PER_DAY


def progress_line(
    number: int, total: int, day: str, seconds: float, archive_bytes: int | None
) -> str:
    size = "no archive" if archive_bytes is None else f"{archive_bytes / 1e6:.0f} MB"
    return f"day {number}/{total}: {day}, {seconds:.0f} s, {size}"


def run_days(
    dates: Sequence[str],
    run_day: Callable[[int, str], DayRun],
    *,
    archive_limit: int,
    seconds_limit: float,
) -> tuple[list[DayRun], list[str]]:
    """Run each date in turn, and stop after the first one over a limit: the days run, and that day's breaches."""
    days: list[DayRun] = []
    for number, day in enumerate(dates, start=1):
        run = run_day(number, day)
        days.append(run)
        named = f"day {number} ({day})"
        breaches = []
        if run.seconds > seconds_limit:
            breaches.append(
                f"{named} took {run.seconds:.1f} s, over {seconds_limit:.0f} s"
            )
        if run.archive_bytes > archive_limit:
            breaches.append(
                f"{named} left an archive of {run.archive_bytes} bytes, over {archive_limit}"
            )
        if breaches:
            return days, breaches
    return days, []


def growth_breaches(days: Sequence[DayRun], growth_limit: float) -> list[str]:
    """Whether the last five days are too much slower than days 3 to 7, or those of them before the last five; not judged on a short run."""
    if len(days) < GROWTH_FROM_DAYS:
        return []
    last_early = min(7, len(days) - 5)
    early = mean(day.seconds for day in days[2:last_early])
    late = mean(day.seconds for day in days[-5:])
    if late <= growth_limit * early:
        return []
    return [
        (
            f"days {len(days) - 4} to {len(days)} average {late:.0f} s,"
            f" over {growth_limit} times the {early:.0f} s of days 3 to {last_early}"
        )
    ]
