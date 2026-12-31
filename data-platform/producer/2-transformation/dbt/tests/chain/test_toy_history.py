"""A toy dbt project against the real core and Trino, as `sa-dbt`. The tests run in file order on one history."""

import pytest
from helpers import TOY_PROJECT, Chain

pytestmark = pytest.mark.chain

HISTORY = "dim.toy_card_history"
MODEL = "dim.toy_card"
CREATED = "2025-12-31 08:30:00.123456 UTC"
CHANGED = "2026-01-02 08:30:00.123456 UTC"
CHANGED_AGAIN = "2026-01-03 08:30:00.123456 UTC"
DAY_2 = [
    ["card_000001", "active", CREATED, CHANGED],
    ["card_000001", "blocked", CHANGED, None],
    ["card_000002", "active", CREATED, None],
]


def versions(chain: Chain, table: str) -> list[list[str | None]]:
    [rows] = chain.query(
        f"select card_id, status, valid_from, valid_to from {table} order by card_id, valid_from"
    )
    return rows


def tables(chain: Chain) -> list[str]:
    [rows] = chain.query("show tables from dim like 'toy%'")
    return sorted(name for [name] in rows)


def test_day_1_gives_one_open_row_per_key(chain: Chain) -> None:
    chain.dbt_build_ok(TOY_PROJECT, "2026-01-01")

    expected = [
        ["card_000001", "active", CREATED, None],
        ["card_000002", "active", CREATED, None],
    ]
    assert versions(chain, HISTORY) == expected
    assert versions(chain, MODEL) == expected


def test_day_2_closes_the_changed_row_where_the_next_one_starts(chain: Chain) -> None:
    chain.dbt_build_ok(TOY_PROJECT, "2026-01-02")

    assert versions(chain, HISTORY) == DAY_2
    assert versions(chain, MODEL) == DAY_2


def test_day_2_again_changes_nothing(chain: Chain) -> None:
    before = [chain.content_hash(table) for table in (HISTORY, MODEL)]

    chain.dbt_build_ok(TOY_PROJECT, "2026-01-02", hour=22)

    assert [chain.content_hash(table) for table in (HISTORY, MODEL)] == before
    [loaded] = chain.query(f"select distinct _loaded_at from {MODEL}")
    assert loaded == [["2026-01-02 22:00:00.000000 UTC"]]


def test_no_temporary_table_is_left(chain: Chain) -> None:
    assert tables(chain) == ["toy_card", "toy_card_history"]


def test_day_3_adds_to_the_history_after_the_core_went_down_and_up(
    chain: Chain,
) -> None:
    chain.down()
    chain.core_up()
    chain.trino_up("sa-dbt")
    assert versions(chain, HISTORY) == DAY_2

    chain.dbt_build_ok(TOY_PROJECT, "2026-01-03")

    expected = [
        ["card_000001", "active", CREATED, CHANGED],
        ["card_000001", "blocked", CHANGED, CHANGED_AGAIN],
        ["card_000001", "active", CHANGED_AGAIN, None],
        ["card_000002", "active", CREATED, None],
    ]
    assert versions(chain, HISTORY) == expected
    assert versions(chain, MODEL) == expected
    assert tables(chain) == ["toy_card", "toy_card_history"]
