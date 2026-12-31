import json
import os
import shutil
import signal
import sqlite3
import subprocess
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from importlib.util import module_from_spec, spec_from_file_location
from itertools import pairwise
from pathlib import Path
from types import ModuleType

import pytest

from orchestration import DAGS_FOLDER, LEAF

STEPS = [
    ("payments-service", ["simulate", "--logical-date", "{logical_date}"]),
    ("batch-ingest", ["land-oltp", "--logical-date", "{logical_date}"]),
    ("batch-ingest", ["land-ecb", "--logical-date", "{logical_date}"]),
    ("trino", ["up", "--principal", "sa-dbt"]),
    ("dbt", ["build-day", "--trino-url", "{trino_url}"]),
    ("payments-service", ["finish-day", "--logical-date", "{logical_date}"]),
    ("trino", ["down"]),
]
TASKS = [
    "payments-service-simulate",
    "batch-ingest-land-oltp",
    "batch-ingest-land-ecb",
    "trino-up",
    "dbt-build-day",
    "payments-service-finish-day",
    "trino-down",
]
URL = "http://127.0.0.1:55012"

# records its arguments; fails with status 3 when a file `fail-<command>` is beside the leaves
STAND_IN = """#!/bin/sh
leaf=$2
shift 2
echo "$(basename "$leaf") $*" >> "$leaf/../calls"
env | grep '^AIRFLOW' >> "$leaf/../airflow-variables"
if [ -e "$leaf/../fail-$1" ]; then echo "$1 broke for its own reason" >&2; exit 3; fi
if [ -e "$leaf/../hang-$1" ]; then sleep 300; fi
if [ "$1" = address ]; then echo {url}; else echo "$1 did its work"; fi
"""


@dataclass
class Leaves:
    """Leaf folders whose `bake` only records what it was asked to do."""

    folder: Path
    steps: Path
    project: str

    @property
    def home(self) -> Path:
        return LEAF / ".airflow" / self.project

    def airflow_variables(self) -> str:
        """The `AIRFLOW*` variables the leaf commands saw."""
        return (self.folder / "airflow-variables").read_text()

    def calls(self) -> list[str]:
        return (self.folder / "calls").read_text().splitlines()

    def fail(self, command: str) -> None:
        (self.folder / f"fail-{command}").touch()

    def command(self, day: str = "2026-01-01") -> list[str]:
        options = ("--logical-date", day, "--steps", str(self.steps))
        return ["bake", "dags-test", *options, "--project", self.project]

    def env(self) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("AIRFLOW")}
        return env

    def dags_test(
        self, day: str = "2026-01-01", **env: str
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self.command(day),
            cwd=LEAF,
            env=self.env() | env,
            capture_output=True,
            text=True,
            check=False,
        )


def write_steps(folder: Path, steps: list[tuple[str, list[str]]]) -> Path:
    handed = {
        "trino": str(folder / "trino"),
        "steps": [{"leaf": str(folder / leaf), "args": args} for leaf, args in steps],
    }
    file = folder / "steps.json"
    file.write_text(json.dumps(handed))
    return file


@pytest.fixture
def leaves(tmp_path: Path) -> Iterator[Leaves]:
    for name in {leaf for leaf, _ in STEPS}:
        bake = tmp_path / name / ".venv/bin/bake"
        bake.parent.mkdir(parents=True)
        bake.write_text(STAND_IN.format(url=URL))
        bake.chmod(0o755)
    found = Leaves(tmp_path, write_steps(tmp_path, STEPS), f"t{uuid.uuid4().hex[:8]}")
    yield found
    shutil.rmtree(found.home, ignore_errors=True)


def load_dag(monkeypatch: pytest.MonkeyPatch, steps: Path) -> ModuleType:
    monkeypatch.setenv("BATCH_PAYMENTS_STEPS", str(steps))
    spec = spec_from_file_location("batch_payments", DAGS_FOLDER / "batch_payments.py")
    assert spec and spec.loader
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("steps", "tasks"),
    [
        (STEPS, TASKS),
        # a Trino that was running is neither started nor stopped
        ([s for s in STEPS if s[0] != "trino"], [t for t in TASKS if "trino" not in t]),
    ],
)
def test_the_dag_has_one_task_per_step_in_the_order_handed_over(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    steps: list[tuple[str, list[str]]],
    tasks: list[str],
) -> None:
    dag = load_dag(monkeypatch, write_steps(tmp_path, steps)).dag
    assert dag.dag_id == "batch_payments"
    assert [t.task_id for t in dag.topological_sort()] == tasks
    for before, after in pairwise(tasks):
        assert after in dag.get_task(before).downstream_task_ids


def test_a_scheduled_run_is_for_the_day_before_it_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dag = load_dag(monkeypatch, write_steps(tmp_path, STEPS)).dag

    # its `logical_date` is the start of this interval
    assert dag.timetable.interval == timedelta(days=1)


def test_a_run_without_a_logical_date_says_how_to_pass_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = load_dag(monkeypatch, write_steps(tmp_path, STEPS))
    # what Airflow gives a task after a bare `airflow dags trigger`
    monkeypatch.setattr(module, "get_current_context", dict)

    with pytest.raises(RuntimeError, match=r"--logical-date YYYY-MM-DD"):
        module.run_step(str(tmp_path / "dbt"), ["build-day"])


@pytest.mark.parametrize("caller", ["variable", "airflow.cfg"])
def test_the_callers_timezone_does_not_move_the_day(
    leaves: Leaves, caller: str
) -> None:
    env = {}
    if caller == "variable":
        env["AIRFLOW__CORE__DEFAULT_TIMEZONE"] = "Asia/Bangkok"
    else:
        leaves.home.mkdir(parents=True)
        config = "[core]\ndefault_timezone = Asia/Bangkok\n"
        (leaves.home / "airflow.cfg").write_text(config)

    result = leaves.dags_test(**env)

    assert result.returncode == 0, result.stdout + result.stderr
    assert leaves.calls()[0] == "payments-service simulate --logical-date 2026-01-01"
    assert "Bangkok" not in leaves.airflow_variables()


def test_a_bad_date_fails_the_command_without_a_traceback(leaves: Leaves) -> None:
    result = leaves.dags_test("2026-13-01")

    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "--logical-date" in output
    assert "Traceback" not in output


def test_a_run_calls_each_leaf_for_the_date_passed_in(
    leaves: Leaves, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "made-up-local-secret")

    result = leaves.dags_test()

    assert result.returncode == 0, result.stdout + result.stderr
    assert leaves.calls() == [
        "payments-service simulate --logical-date 2026-01-01",
        "batch-ingest land-oltp --logical-date 2026-01-01",
        "batch-ingest land-ecb --logical-date 2026-01-01",
        "trino up --principal sa-dbt",
        "trino address",
        f"dbt build-day --trino-url {URL}",
        "payments-service finish-day --logical-date 2026-01-01",
        "trino down",
    ]
    # nor Airflow's own settings
    assert leaves.airflow_variables() == ""
    assert "build-day did its work" in result.stdout
    assert "made-up-local-secret" not in result.stdout + result.stderr
    with sqlite3.connect(leaves.home / "airflow.db") as db:
        stored = "\n".join(db.iterdump())
        assert db.execute("select count(*) from connection").fetchone() == (0,)
    assert "batch_payments" in stored
    for file in leaves.home.rglob("*"):
        if file.is_file():
            assert b"made-up-local-secret" not in file.read_bytes(), file
    # a second run of the same date starts over
    assert leaves.dags_test().returncode == 0
    assert len(leaves.calls()) == 16


THROUGH_BUILD = ["simulate", "land-oltp", "land-ecb", "up", "address", "build-day"]
THROUGH_FINISH = [*THROUGH_BUILD, "finish-day", "down"]


@pytest.mark.parametrize(
    ("failing", "ran"),
    [
        ("land-oltp", ["simulate", "land-oltp"]),
        ("land-ecb", ["simulate", "land-oltp", "land-ecb"]),
        # `down` still runs, `finish-day` does not
        ("build-day", [*THROUGH_BUILD, "down"]),
        ("finish-day", THROUGH_FINISH),
        ("down", THROUGH_FINISH),
    ],
)
def test_a_failing_step_fails_the_command_with_its_own_error(
    leaves: Leaves, failing: str, ran: list[str]
) -> None:
    leaves.fail(failing)

    result = leaves.dags_test()

    assert result.returncode == 3, result.stdout + result.stderr
    assert f"{failing} broke for its own reason" in result.stdout + result.stderr
    assert [call.split()[1] for call in leaves.calls()] == ran


def test_ctrl_c_ends_the_run_and_starts_no_later_step(leaves: Leaves) -> None:
    (leaves.folder / "hang-land-oltp").touch()
    # a terminal's Ctrl-C reaches the whole process group
    run = subprocess.Popen(
        leaves.command(),
        cwd=LEAF,
        env=leaves.env(),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 200
        while not (leaves.folder / "calls").exists() or len(leaves.calls()) < 2:
            assert run.poll() is None and time.monotonic() < deadline
            time.sleep(0.2)
        os.killpg(run.pid, signal.SIGINT)
        assert run.wait(timeout=100) != 0
    finally:
        if run.poll() is None:
            os.killpg(run.pid, signal.SIGKILL)
    assert [call.split()[1] for call in leaves.calls()] == ["simulate", "land-oltp"]
