"""The leaf's own snapshots on the real Trino, after a run that failed half way. The tests run in file order."""

import shutil
from pathlib import Path

import pytest
from helpers import LEAF, Chain

pytestmark = pytest.mark.chain

SNAPSHOTS = (
    *("--select", "+dim__card_history", "+dim__merchant_history"),
    # leaves out the tests that also read models this selection does not build
    *("--indirect-selection", "buildable"),
)
LEFTOVERS = ("dim.card_history__dbt_tmp", "dim.merchant_history__dbt_tmp")


@pytest.fixture
def without_pre_hook(tmp_path: Path) -> Path:
    """A copy of the leaf's dbt project whose snapshots have no pre-hook."""
    project = tmp_path / "without_pre_hook"
    for folder in ("models", "macros", "snapshots", "data_tests"):
        shutil.copytree(LEAF / folder, project / folder)
    lines = (LEAF / "dbt_project.yml").read_text().splitlines(keepends=True)
    kept = [line for line in lines if "+pre_hook:" not in line]
    assert len(kept) == len(lines) - 1
    (project / "dbt_project.yml").write_text("".join(kept))
    return project


def test_a_leftover_temporary_table_stops_a_snapshot_without_the_pre_hook(
    chain: Chain, without_pre_hook: Path
) -> None:
    chain.dbt_build_ok(LEAF, "2026-01-01", *SNAPSHOTS)
    chain.query(*(f"create table {table} (id integer)" for table in LEFTOVERS))

    result = chain.dbt_build(without_pre_hook, "2026-01-02", *SNAPSHOTS)

    assert result.returncode == 1
    for table in LEFTOVERS:
        assert f"'{table}' already exists" in result.stdout.replace("pay.", "")


def test_the_pre_hook_lets_both_snapshots_recover(chain: Chain) -> None:
    chain.dbt_build_ok(LEAF, "2026-01-02", *SNAPSHOTS)

    [cards, merchants, leftovers] = chain.query(
        "select status, valid_from, valid_to from dim.card_history"
        " where card_id = 'card_000001' order by valid_from",
        "select risk_category, valid_from, valid_to from dim.merchant_history"
        " where merchant_id = 'mer_000001' order by valid_from",
        "show tables from dim like '%dbt_tmp'",
    )
    created = "2025-12-31 00:00:00.000000 UTC"
    changed = "2026-01-02 00:00:00.000000 UTC"
    assert cards == [["active", created, changed], ["blocked", changed, None]]
    assert merchants == [["low", created, changed], ["medium", changed, None]]
    assert leftovers == []
