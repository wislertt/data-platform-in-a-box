"""Done check D3: the same seed gives the same tables, another seed other ones; needs Docker."""

from tests.acceptance.constants import (
    OTHER_SEED,
    SAME_SEED_DATES,
    SAME_SEED_SCHEMAS,
    SEED,
)
from tests.acceptance.stack import Stack, throwaway_platform


def fresh_run(stack: Stack, seed: str, day: str) -> None:
    stack.run("down", "--volumes")
    stack.env["SIMULATOR_SEED"] = seed
    stack.run("up")
    stack.run("e2e", "2-batch", "--logical-date", day)


def test_the_seed_alone_decides_the_tables() -> None:
    """D3: two fresh runs of 01-01 and 01-02 hash alike in dim, fact and mart; another seed changes `fact.payment`."""
    first_day, second_day = SAME_SEED_DATES
    first_days, both_days = [], []
    with throwaway_platform() as stack:
        for _ in range(2):
            fresh_run(stack, SEED, first_day)
            first_days.append(stack.lakehouse_hashes(("fact",))["fact.payment"])
            stack.run("e2e", "2-batch", "--logical-date", second_day)
            both_days.append(stack.lakehouse_hashes(SAME_SEED_SCHEMAS))
        fresh_run(stack, OTHER_SEED, first_day)
        other = stack.lakehouse_hashes(("fact",))["fact.payment"]

    assert both_days[0] == both_days[1]
    # against the seed's own first day: two days against one would differ whatever the seed
    assert first_days[0] == first_days[1]
    assert other != first_days[0]
