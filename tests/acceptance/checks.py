"""The done checks' pure parts: nothing here runs a command."""

import csv
import hashlib
import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from html.parser import HTMLParser
from statistics import mean
from typing import Any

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


def long_run_breaches(
    days: Sequence[DayRun],
    *,
    archive_limit: int,
    seconds_limit: float,
    growth_limit: float,
) -> list[str]:
    """Where a 30-day run breaks its limits on state size, time per day and time growth."""
    if len(days) != 30:
        return [f"{len(days)} days ran, not 30"]
    breaches = [
        f"day {number} took {day.seconds:.0f} s, over {seconds_limit}"
        for number, day in enumerate(days, start=1)
        if day.seconds > seconds_limit
    ]
    if days[-1].archive_bytes > archive_limit:
        breaches.append(
            f"day 30's archive has {days[-1].archive_bytes} bytes, over {archive_limit}"
        )
    early = mean(day.seconds for day in days[2:7])
    late = mean(day.seconds for day in days[25:30])
    if late > growth_limit * early:
        breaches.append(
            f"days 26 to 30 average {late:.0f} s, over {growth_limit} times the {early:.0f} s of days 3 to 7"
        )
    return breaches
