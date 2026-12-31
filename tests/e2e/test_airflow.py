"""`bake e2e 2-batch --orchestrator airflow`: the DAG fills the same tables `bake` does; needs Docker."""

import shutil
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path

import pytest

from scripts.bakefile.locations import ORCHESTRATION_LEAF
from tests.acceptance.constants import DATES, SAME_SEED_SCHEMAS
from tests.acceptance.stack import Stack, throwaway_platform
from tests.e2e.test_batch_payments import running_services
from tests.helpers import REPO

DAY = DATES[0]
BY_AIRFLOW = ("e2e", "2-batch", "--logical-date", DAY, "--orchestrator", "airflow")


def airflow_home(stack: Stack) -> Path:
    return REPO / ORCHESTRATION_LEAF / ".airflow" / stack.project


@dataclass(frozen=True)
class OneDay:
    stack: Stack
    by_bake: dict[str, str]
    by_airflow: dict[str, str]


@pytest.fixture(scope="module")
def one_day() -> Generator[OneDay]:
    # one platform at a time: two would not fit in memory
    with throwaway_platform() as stack:
        stack.run("up")
        stack.run("e2e", "2-batch", "--logical-date", DAY)
        by_bake = stack.lakehouse_hashes(SAME_SEED_SCHEMAS)
    with throwaway_platform() as stack:
        try:
            stack.run("up")
            stack.run(*BY_AIRFLOW)
            yield OneDay(stack, by_bake, stack.lakehouse_hashes(SAME_SEED_SCHEMAS))
        finally:
            shutil.rmtree(airflow_home(stack), ignore_errors=True)


def test_the_dag_fills_the_same_tables_as_bake(one_day: OneDay) -> None:
    assert one_day.by_airflow == one_day.by_bake


def test_airflow_keeps_no_secret(one_day: OneDay) -> None:
    home = airflow_home(one_day.stack)

    assert (home / "airflow.db").exists()
    for file in home.rglob("*"):
        if file.is_file():
            assert b"local-secret" not in file.read_bytes(), file


def test_a_failing_step_fails_the_command_and_stops_trino(one_day: OneDay) -> None:
    a_file = one_day.stack.folder / "a-file"
    a_file.touch()

    code, output = Stack(
        one_day.stack.project,
        one_day.stack.folder,
        one_day.stack.env | {"DBT_TARGET_PATH": str(a_file / "target")},
    ).bake(*BY_AIRFLOW)

    assert code != 0
    assert "NotADirectoryError" in output
    assert "trino" not in running_services(one_day.stack.project)
