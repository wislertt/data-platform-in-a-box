"""Done check D7: 30 daily runs, each from the state alone, keep state and time bounded; needs Docker, runs in CI only."""

import json
import time
from pathlib import Path

from tests.acceptance.checks import DayRun, long_run_breaches
from tests.acceptance.constants import (
    ARCHIVE_LIMIT_BYTES,
    DAY_LIMIT_SECONDS,
    GROWTH_LIMIT,
    PAYMENTS_PER_DATE,
    THIRTY_DATES,
)
from tests.acceptance.stack import Stack, throwaway_platform

DAYS_FILE = Path(__file__).parent / "build" / "days.jsonl"


def archive_bytes(stack: Stack, day: str) -> int | None:
    found = list(stack.state_dir.rglob(f"state-d-*-{day}.tar.gz"))
    return found[0].stat().st_size if found else None


def daily_run(stack: Stack, day: str) -> DayRun:
    """One day on a machine that keeps nothing: pull the state, run, push it; the line is written also on failure."""
    stack.run("down", "--volumes")
    started = time.monotonic()
    try:
        stack.run("state", "pull")
        stack.run("e2e", "--logical-date", day)
        stack.run("state", "push", "--label", day)
    finally:
        seconds = time.monotonic() - started
        size = archive_bytes(stack, day)
        line = {"logical_date": day, "seconds": seconds, "archive_bytes": size}
        with DAYS_FILE.open("a") as days:
            days.write(json.dumps(line) + "\n")
    assert size is not None, f"no snapshot of {day} in {stack.state_dir}"
    return DayRun(seconds, size)


def test_thirty_days_keep_state_and_time_bounded() -> None:
    """D7: day 30's archive, each day's time and the growth of the last five days stay under their limits."""
    DAYS_FILE.parent.mkdir(exist_ok=True)
    DAYS_FILE.write_text("")
    with throwaway_platform() as stack:
        days = [daily_run(stack, day) for day in THIRTY_DATES]
        stack.run("state", "pull")
        stack.run("up")
        [dates] = stack.trino(
            "select payment_date, count(*) from pay.fact.payment group by 1"
        )

    # a pull that restored nothing would still pass every limit, so the state must hold every day
    assert dict(dates.rows) == dict.fromkeys(THIRTY_DATES, PAYMENTS_PER_DATE)
    assert (
        long_run_breaches(
            days,
            archive_limit=ARCHIVE_LIMIT_BYTES,
            seconds_limit=DAY_LIMIT_SECONDS,
            growth_limit=GROWTH_LIMIT,
        )
        == []
    )
