"""`bake measure` on a real stage, on the real core in a Compose project of its own; needs Docker."""

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import uuid
from collections.abc import Generator
from pathlib import Path

import pytest

from tests.helpers import REPO, run_bake

PROJECT = f"dpbox-test-{uuid.uuid4().hex[:6]}"
FOLDER = Path(tempfile.mkdtemp(prefix="dpbox-test-measure-"))
ENV = {
    "ENV": "d",
    "COMPOSE_PROJECT_NAME": PROJECT,
    "LOCAL_AWS_CONFIG": str(FOLDER / "aws-config"),
}
DATE = ("--logical-date", "2026-01-01")
CORE = {"store", "postgres", "polaris"}


def bake(*args: str) -> None:
    code, output = run_bake(*args, env=ENV)
    assert code == 0, f"bake {' '.join(args)} failed:\n{output}"


def containers() -> list[str]:
    """Every container, running or not, that is in the project or on its network."""
    found: set[str] = set()
    for owned in (
        f"label=com.docker.compose.project={PROJECT}",
        f"network={PROJECT}_default",
    ):
        listed = subprocess.run(
            ["docker", "ps", "--all", "--quiet", "--filter", owned],
            capture_output=True,
            text=True,
            check=True,
        )
        found |= set(listed.stdout.split())
    return sorted(found)


@pytest.fixture(scope="module", autouse=True)
def project_removed_afterwards() -> Generator[None]:
    try:
        yield
    finally:
        bake("down", "--volumes")
        shutil.rmtree(FOLDER, ignore_errors=True)


@pytest.fixture(scope="module")
def core_with_a_landed_day() -> None:
    bake("up")
    bake("e2e", "2-batch", *DATE)


@pytest.mark.usefixtures("core_with_a_landed_day")
def test_a_real_stage_is_measured_and_held_to_its_budget(tmp_path: Path) -> None:
    out = tmp_path / "measurement.json"
    command = ["measure", "5-site", *DATE, "--out", str(out)]

    code, output = run_bake(*command, env=ENV)

    assert code == 0, output
    assert "stage 5-site" in output
    written = json.loads(out.read_text())
    assert written["stage"] == "5-site"
    assert written["logical_date"] == "2026-01-01"
    assert written["budget_bytes"] == 7_000_000_000
    assert written["duration_seconds"] > 0
    assert 0 < written["longest_gap_seconds"] <= 15
    assert set(written["containers"]) >= CORE
    peaks = written["containers"].values()
    assert max(peaks) <= written["total_peak_bytes"] <= sum(peaks)

    out.unlink()
    code, output = run_bake(*command, "--budget-bytes", "1", env=ENV)

    assert code == 1, output
    assert "over the budget" in output
    assert json.loads(out.read_text())["budget_bytes"] == 1


def test_ctrl_c_leaves_no_container(tmp_path: Path) -> None:
    bake("down")
    with (tmp_path / "output").open("w") as output:
        # a session of its own, so the signal reaches the whole run as a terminal's Ctrl-C does
        run = subprocess.Popen(
            ["bake", "measure", "5-site", *DATE, "--out", str(tmp_path / "out.json")],
            cwd=REPO,
            env=os.environ | ENV,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            while not containers():
                assert run.poll() is None, (tmp_path / "output").read_text()
                time.sleep(0.5)
            os.killpg(run.pid, signal.SIGINT)
            run.wait(timeout=600)
        finally:
            if run.poll() is None:
                os.killpg(run.pid, signal.SIGKILL)

    assert run.returncode != 0
    assert containers() == [], (tmp_path / "output").read_text()
    assert not (tmp_path / "out.json").exists()
