"""`bake measure`: the arithmetic over samples and what the command does around a stage, with fake probes and a fake `docker`; no Docker."""

import json
import os
import stat
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest
import typer

from scripts.bakefile.measure import (
    DockerError,
    DockerProbe,
    SamplingError,
    measure,
)
from scripts.bakefile.stages import Stage
from tests.helpers import REPO, loaded_bakebook, run_bake

MB = 1_000_000
# what stage `5-site` runs when no Trino is up
SITE_STAGE = ["trino up", "site export", "trino down", "site build"]
# Compose project `p` with its core running, one container per service
RUNNING = """case "$1 $2" in
"compose --project-name") printf 'store\\npostgres\\npolaris\\n' ;;
"ps --filter") printf 'aaa\\tstore\\nbbb\\tpolaris\\n' ;;
"stats --no-stream") printf 'aaa\\t100MB / 8GB\\nbbb\\t200MB / 8GB\\n' ;;
esac
"""


class FakeProbe:
    """Plays back one snapshot per sample, then reports nothing running."""

    def __init__(self, *snapshots: dict[str, int]) -> None:
        self.snapshots = list(snapshots)
        self.played = threading.Event()

    def memory(self) -> dict[str, int]:
        if self.snapshots:
            return self.snapshots.pop(0)
        self.played.set()
        return {}


def test_containers_that_peak_at_different_times_are_not_added_up() -> None:
    probe = FakeProbe(
        {"spark": 500 * MB, "store": 100 * MB},
        {"trino": 400 * MB, "store": 300 * MB},
        {"store": 200 * MB},
    )

    result = measure(lambda: probe.played.wait(5), probe, interval=0)

    assert result.containers == {
        "spark": 500 * MB,
        "trino": 400 * MB,
        "store": 300 * MB,
    }
    assert result.total_peak_bytes == 700 * MB


def test_a_sample_that_fails_is_reported_and_the_rest_still_count() -> None:
    played = threading.Event()
    answers = [{"store": 100 * MB}, OSError("docker is busy"), {"store": 300 * MB}]

    class Flaky:
        def memory(self) -> dict[str, int]:
            if not answers:
                played.set()
                return {}
            answer = answers.pop(0)
            if isinstance(answer, OSError):
                raise answer
            return answer

    result = measure(lambda: played.wait(5), Flaky(), interval=0)

    assert result.total_peak_bytes == 300 * MB
    assert [str(error) for error in result.missed] == ["docker is busy"]


def test_a_workload_that_fails_stops_the_sampler_and_keeps_its_error() -> None:
    before = threading.active_count()
    error = KeyboardInterrupt()

    def workload() -> None:
        raise error

    with pytest.raises(KeyboardInterrupt) as raised:
        measure(workload, FakeProbe(), interval=0)

    assert raised.value is error
    assert threading.active_count() == before


class Ticking:
    """A probe and clock in one: each sample takes the next step's seconds, and a `False` step fails."""

    def __init__(self, *steps: tuple[float, bool], after: float = 0) -> None:
        self.now = 0.0
        self.steps = list(steps)
        self.after = after
        self.played = threading.Event()

    def clock(self) -> float:
        return self.now

    def memory(self) -> dict[str, int]:
        if not self.steps:
            self.played.set()
            return {}
        seconds, good = self.steps.pop(0)
        self.now += seconds
        if not good:
            raise DockerError("docker stats exited 1: daemon is busy")
        return {"store": 100 * MB}

    def workload(self) -> None:
        assert self.played.wait(5)
        self.now += self.after


@pytest.mark.parametrize(
    "steps",
    [
        [
            (2, True),
            (2, False),
            (2, False),
            (2, False),
            (2, False),
            (2, False),
            (2, False),
            (2, False),
            (2, True),
        ],
        [(16, False), (1, True)],
        [(1, True), (16, False)],
    ],
    ids=["many in a row", "at the start", "at the end"],
)
def test_a_long_time_without_a_good_sample_fails_and_names_the_docker_error(
    steps: list[tuple[float, bool]],
) -> None:
    probe = Ticking(*steps)

    with pytest.raises(SamplingError, match="daemon is busy"):
        measure(probe.workload, probe, interval=0, clock=probe.clock)


def test_one_hung_call_on_a_busy_computer_still_passes() -> None:
    probe = Ticking((2, True), (8, False), (2, True), after=1)

    result = measure(probe.workload, probe, interval=0, clock=probe.clock)

    assert result.longest_gap_seconds == 10
    assert result.total_peak_bytes == 100 * MB


def test_samples_keep_coming_at_the_default_interval() -> None:
    third = threading.Event()
    taken: list[None] = []

    class Counting:
        def memory(self) -> dict[str, int]:
            taken.append(None)
            if len(taken) == 3:
                third.set()
            return {}

    def workload() -> None:
        assert third.wait(2)

    measure(workload, Counting())


def test_what_the_workload_leaves_running_counts_too() -> None:
    sampled = threading.Event()
    left: dict[str, int] = {}

    class Late:
        def memory(self) -> dict[str, int]:
            found = dict(left)
            sampled.set()
            return found

    def workload() -> None:
        assert sampled.wait(5)
        left["trino"] = 900 * MB

    result = measure(workload, Late(), interval=10)

    assert result.total_peak_bytes == 900 * MB


def test_a_stats_call_that_keeps_failing_gives_docker_s_error(tmp_path: Path) -> None:
    docker = fake_docker(
        tmp_path,
        """case "$1" in
ps) printf 'aaa\\tpolaris\\n' ;;
stats) echo 'the daemon is busy' >&2; exit 1 ;;
esac
""",
    )

    with pytest.raises(DockerError, match="stats exited 1: the daemon is busy"):
        DockerProbe("p", str(docker)).memory()


def fake_docker(folder: Path, script: str) -> Path:
    """Put a `docker` that runs the shell `script` into `folder`."""
    path = folder / "docker"
    path.write_text("#!/bin/sh\n" + script)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def test_the_docker_probe_reads_each_compose_service_s_memory(tmp_path: Path) -> None:
    docker = fake_docker(
        tmp_path,
        """case "$1 $3 $5" in
"ps label=com.docker.compose.project=p "*'"com.docker.compose.service"'*) printf 'aaa\\tpolaris\\nbbb\\tspark\\nccc\\tspark\\n' ;;
"stats "*) printf 'aaa\\t1.5GiB / 7.6GiB\\nbbb\\t512MiB / 7.6GiB\\nccc\\t100kB / 7.6GiB\\n' ;;
esac
""",
    )

    assert DockerProbe("p", str(docker)).memory() == {
        "polaris": 1_610_612_736,
        "spark": 536_870_912 + 100_000,
    }


def test_the_docker_probe_retries_when_a_container_exits_before_stats(
    tmp_path: Path,
) -> None:
    calls = tmp_path / "stats-calls"
    docker = fake_docker(
        tmp_path,
        f"""case "$1" in
ps) printf 'aaa\\tpolaris\\n' ;;
stats)
    echo x >> {calls}
    if [ "$(wc -l < {calls})" -le 2 ]; then echo 'No such container: bbb' >&2; exit 1; fi
    printf 'aaa\\t2GiB / 7.6GiB\\nbbb\\t-- / --\\n' ;;
esac
""",
    )

    assert DockerProbe("p", str(docker)).memory() == {"polaris": 2 * 1024**3}


class Measure:
    """`bake measure 5-site` on the real root in Compose project `p`, with a fake `docker`; each leaf command is recorded instead of run."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, folder: Path) -> None:
        self.commands: list[str] = []
        self.failing: BaseException | None = None
        self.stage_lasts: Callable[[], bool] = lambda: True
        self.out = folder / "measurement.json"
        self.docker = folder
        fake_docker(folder, RUNNING)
        monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("COMPOSE_PROJECT_NAME", "p")
        monkeypatch.setenv("LOCAL_AWS_CONFIG", str(folder / "aws-config"))
        self.root = loaded_bakebook(monkeypatch, REPO / "bakefile.py", "d")
        ctx = SimpleNamespace(run=self._run, dry_run=False)
        monkeypatch.setattr(type(self.root), "ctx", ctx)
        monkeypatch.setattr(type(self.root), "_sync_leaf", lambda *_: None)

    def _run(self, command: list[str], **_: object) -> None:
        self.commands.append(" ".join([Path(command[2]).name, *command[3:4]]))
        deadline = time.monotonic() + 10
        while not self.stage_lasts():
            assert time.monotonic() < deadline
            time.sleep(0.01)
        if self.failing:
            raise self.failing

    def fail_first_stats(self, times: int) -> Path:
        """Make `docker stats` fail its first `times` calls, and the stage last until they are over."""
        calls = self.docker / "stats-calls"
        failing = f"""echo x >> {calls}
if [ "$1" = stats ] && [ "$(wc -l < {calls})" -le {times} ]; then echo 'the daemon is busy' >&2; exit 1; fi
"""
        fake_docker(
            self.docker,
            failing.replace("echo x", '[ "$1" != stats ] || echo x') + RUNNING,
        )
        self.stage_lasts = lambda: (
            calls.exists() and len(calls.read_text().split()) > times
        )
        return calls

    def run(self, budget_bytes: int = 7_000_000_000) -> None:
        self.root.measure_stage(
            stage=Stage.site,
            logical_date="2026-01-01",
            out=self.out,
            budget_bytes=budget_bytes,
        )

    def written(self) -> dict[str, object]:
        return json.loads(self.out.read_text())


@pytest.fixture
def measured(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Measure:
    return Measure(monkeypatch, tmp_path)


@pytest.mark.parametrize("budget", [7_000_000_000, 300 * MB])
def test_a_stage_within_budget_runs_and_writes_every_field(
    measured: Measure, budget: int
) -> None:
    measured.run(budget)

    assert measured.commands == SITE_STAGE
    written = measured.written()
    assert isinstance(written.pop("duration_seconds"), float)
    assert isinstance(written.pop("longest_gap_seconds"), float)
    assert written == {
        "stage": "5-site",
        "logical_date": "2026-01-01",
        "total_peak_bytes": 300 * MB,
        "containers": {"polaris": 200 * MB, "store": 100 * MB},
        "budget_bytes": budget,
    }


def test_over_budget_exits_1_and_still_writes_the_file(
    measured: Measure, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(typer.Exit) as raised:
        measured.run(budget_bytes=300 * MB - 1)

    assert raised.value.exit_code == 1
    assert measured.written()["total_peak_bytes"] == 300 * MB
    assert "over the budget" in capsys.readouterr().err


@pytest.mark.parametrize("error", [typer.Exit(7), KeyboardInterrupt()], ids=type)
def test_a_failing_stage_exits_with_the_stage_s_error_and_writes_nothing(
    measured: Measure, error: BaseException
) -> None:
    measured.failing = error

    with pytest.raises(type(error)) as raised:
        measured.run()

    assert raised.value is error
    assert not measured.out.exists()


def test_a_run_that_sampled_no_container_fails_instead_of_passing_the_budget(
    measured: Measure, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_docker(measured.docker, RUNNING.replace('"ps --filter"', '"none"'))

    with pytest.raises(typer.Exit) as raised:
        measured.run()

    assert raised.value.exit_code == 1
    assert not measured.out.exists()
    assert "no container" in capsys.readouterr().err


def test_a_failed_sample_is_warned_about_with_docker_s_error(
    measured: Measure, capsys: pytest.CaptureFixture[str]
) -> None:
    measured.fail_first_stats(3)

    measured.run()

    assert measured.written()["total_peak_bytes"] == 300 * MB
    # the console wraps long lines
    warned = " ".join(capsys.readouterr().err.split())
    assert "1 memory samples failed" in warned
    assert "stats exited 1: the daemon is busy" in warned


def test_a_dry_run_takes_no_sample_and_writes_nothing(measured: Measure) -> None:
    calls = measured.fail_first_stats(0)
    measured.stage_lasts = lambda: True
    measured.root.ctx.dry_run = True

    measured.run()

    assert measured.commands == SITE_STAGE
    assert not calls.exists()
    assert not measured.out.exists()


def test_a_missing_out_folder_fails_before_the_stage_runs(measured: Measure) -> None:
    measured.out = measured.out.parent / "no-such-folder" / "out.json"

    with pytest.raises(typer.Exit):
        measured.run()

    assert measured.commands == []


def test_an_out_that_is_a_folder_is_refused_before_the_stage_runs(
    tmp_path: Path,
) -> None:
    fake_docker(tmp_path, f"echo x >> {tmp_path / 'calls'}; exit 7")
    env = {
        "ENV": "d",
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "COMPOSE_PROJECT_NAME": "p",
        "LOCAL_AWS_CONFIG": str(tmp_path / "aws-config"),
    }
    date = ["--logical-date", "2026-01-01"]

    code, output = run_bake("measure", "5-site", *date, "--out", str(tmp_path), env=env)

    assert code == 2, output
    assert "directory" in output
    assert not (tmp_path / "calls").exists()


def test_bake_keeps_the_stage_s_output_and_exit_code(tmp_path: Path) -> None:
    fake_docker(
        tmp_path,
        RUNNING.replace(
            "esac", '"run --rm") echo "the site broke" >&2; exit 7 ;;\nesac'
        ),
    )
    aws_config = tmp_path / "aws-config"
    aws_config.write_text(
        "[default]\naws_access_key_id=a\naws_secret_access_key=b\nregion=c\n"
        "[profile sa-site]\naws_access_key_id=d\naws_secret_access_key=e\nregion=c\n"
    )
    env = {
        "ENV": "d",
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "COMPOSE_PROJECT_NAME": "p",
        "LOCAL_AWS_CONFIG": str(aws_config),
    }
    date = ["--logical-date", "2026-01-01"]

    code, output = run_bake(
        "measure", "5-site", *date, "--out", str(tmp_path / "out.json"), env=env
    )

    assert code == 7, output
    assert "the site broke" in output


def test_the_root_has_the_command() -> None:
    code, output = run_bake("measure", "--help")

    assert code == 0, output
    for option in ["STAGE", "--logical-date", "--out", "--budget-bytes"]:
        assert option in output
