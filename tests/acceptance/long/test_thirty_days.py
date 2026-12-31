"""Done check D7: up to 30 daily runs, each from the state alone, keep state and time bounded; needs Docker, runs in CI only.

`LONG_RUN_DAYS` sets the number of days, 30 by default.
"""

import json
import os
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path

import pytest

from tests.acceptance.checks import (
    DayRun,
    archive_limit_bytes,
    growth_breaches,
    long_run_dates,
    progress_line,
    run_days,
)
from tests.acceptance.constants import (
    COMMAND_LIMIT_SECONDS,
    DAY_LIMIT_SECONDS,
    GROWTH_LIMIT,
    LONG_RUN_DAYS,
    PAYMENTS_PER_DATE,
)
from tests.acceptance.stack import Stack, throwaway_platform

DAYS_FILE = Path(__file__).parent / "build" / "days.jsonl"


def archive_bytes(stack: Stack, day: str) -> int | None:
    found = list(stack.state_dir.rglob(f"state-d-*-{day}.tar.gz"))
    return found[0].stat().st_size if found else None


def daily_run(
    stack: Stack,
    total: int,
    report: Callable[[str], None],
    number: int,
    day: str,
) -> DayRun:
    """One day on a machine that keeps nothing: pull the state, run, push it; its lines are written also on failure."""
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
        report(progress_line(number, total, day, seconds, size))
    assert size is not None, f"no snapshot of {day} in {stack.state_dir}"
    return DayRun(seconds, size)


def test_the_days_keep_state_and_time_bounded(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """D7: each day's time and archive, and the growth of the last five days, stay under their limits."""
    dates = long_run_dates(int(os.environ.get("LONG_RUN_DAYS") or LONG_RUN_DAYS))

    def report(line: str) -> None:
        # past pytest's capture; a job's live log shows a line only once its newline is written
        with capsys.disabled():
            print(f"\n{line}", flush=True)

    DAYS_FILE.parent.mkdir(exist_ok=True)
    DAYS_FILE.write_text("")
    with throwaway_platform(command_limit=COMMAND_LIMIT_SECONDS) as stack:
        days, breaches = run_days(
            dates,
            partial(daily_run, stack, len(dates), report),
            archive_limit=archive_limit_bytes(len(dates)),
            seconds_limit=DAY_LIMIT_SECONDS,
        )
        assert not breaches, "\n".join(breaches)
        breaches = growth_breaches(days, GROWTH_LIMIT)
        assert not breaches, "\n".join(breaches)
        stack.run("state", "pull")
        stack.run("up")
        [counts] = stack.trino(
            "select payment_date, count(*) from pay.fact.payment group by 1"
        )

    assert dict(counts.rows) == dict.fromkeys(dates, PAYMENTS_PER_DATE)
