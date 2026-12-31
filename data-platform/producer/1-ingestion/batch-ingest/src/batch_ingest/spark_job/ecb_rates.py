"""The rates one logical date takes from an ECB CSV answer. Runs on the host and in the Spark image, on Python 3.10."""

import csv
import io
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import NamedTuple

CURRENCIES = ("CHF", "GBP", "JPY", "USD")
COLUMNS = ("CURRENCY", "TIME_PERIOD", "OBS_VALUE")
WINDOW_DAYS = 10
# what `decimal(18,8)` holds
VALUE = re.compile(r"[0-9]{1,10}(\.[0-9]{1,8})?")


class Rate(NamedTuple):
    currency: str
    rate_date: date
    units_per_eur: Decimal


def window_start(day: date) -> date:
    return day - timedelta(WINDOW_DAYS)


def csv_rows(data: bytes) -> list[dict[str, str]]:
    """The rows of a whole CSV answer by column name; ValueError for anything else, such as HTML or a cut-off body."""
    text = data.decode("utf-8-sig")
    if not text.endswith("\n"):
        raise ValueError("it does not end with a newline, so it may be cut off")
    try:
        header, *rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except csv.Error as error:
        raise ValueError(f"it is not CSV: {error}") from error
    if missing := [name for name in COLUMNS if name not in header]:
        raise ValueError(f"its first line has no column {', '.join(missing)}")
    if not rows:
        raise ValueError("it has no rows")
    if any(len(row) != len(header) for row in rows):
        raise ValueError("a line has another number of fields than the first")
    return [dict(zip(header, row)) for row in rows]


def window_rates(data: bytes, day: date) -> list[Rate]:
    """Every rate of the four currencies dated from 10 days before `day` to `day`; ValueError when one has none, is malformed or lacks a date another has."""
    start = window_start(day)
    rates: dict[tuple[str, date], Rate] = {}
    for row in csv_rows(data):
        currency, period, value = (row[name] for name in COLUMNS)
        if currency not in CURRENCIES:
            continue
        rate_date = date.fromisoformat(period)
        if not start <= rate_date <= day:
            continue
        if not VALUE.fullmatch(value) or not Decimal(value):
            raise ValueError(f"{currency} on {rate_date}: {value!r} is not a rate")
        if (currency, rate_date) in rates:
            raise ValueError(f"two rates of {currency} on {rate_date}")
        rates[currency, rate_date] = Rate(currency, rate_date, Decimal(value))
    if missing := sorted(set(CURRENCIES) - {currency for currency, _ in rates}):
        raise ValueError(f"no rate for {', '.join(missing)} from {start} to {day}")
    # the ECB publishes all four on the same days, so a gap is a cut-off answer
    dates = {rate_date for _, rate_date in rates}
    for currency in CURRENCIES:
        if lacking := sorted(d for d in dates if (currency, d) not in rates):
            raise ValueError(f"{currency} has none on {lacking[0]}, others do")
    return list(rates.values())
