"""`bake e2e`: the stage list, and stopping only what the run started; no Docker."""

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import typer

from scripts.bakefile import stages
from scripts.bakefile.stages import CORE_SERVICES, Stage, stages_to_run
from tests.helpers import REPO, loaded_bakebook, run_bake

PROJECT_DOWN = "docker compose --project-name p down"
CORE = ("store", "postgres", "polaris")


def test_without_a_stage_every_stage_runs_in_number_order() -> None:
    assert [stage.value for stage in stages_to_run(None)] == ["2-batch", "5-site"]


def test_a_named_stage_runs_alone() -> None:
    assert stages_to_run(Stage("5-site")) == [Stage("5-site")]


def test_an_unknown_stage_fails_with_the_list_of_stage_names() -> None:
    code, errors = run_bake("e2e", "9-nope", "--logical-date", "2026-01-01")
    assert code != 0
    assert "9-nope" in errors
    assert all(stage.value in errors for stage in Stage)


def test_without_a_logical_date_it_fails() -> None:
    code, errors = run_bake("e2e", "2-batch")
    assert code != 0
    assert "--logical-date" in errors


def declare(root: Path, service: str) -> None:
    """Give the core leaf that owns `service` a Compose file under `root` declaring it."""
    leaf = next(leaf for leaf, name in CORE_SERVICES.items() if name == service)
    (root / leaf).mkdir(parents=True)
    (root / leaf / "compose.yaml").write_text(f"services:\n    {service}: {{}}\n")


class Chain:
    """`bake e2e 5-site` on the real root in Compose project `p`, recording each command instead of running it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
        self.commands: list[str] = []
        self.failing: dict[str, int] = {}
        self.running: tuple[str, ...] = ()
        compose_files = stages.compose_files
        monkeypatch.setattr(
            stages,
            "compose_files",
            lambda leaf: compose_files(root / leaf.relative_to(REPO)),
        )
        monkeypatch.setattr(subprocess, "run", self._docker_ps)
        monkeypatch.setenv("COMPOSE_PROJECT_NAME", "p")
        monkeypatch.setenv("LOCAL_AWS_CONFIG", str(root / "aws-config"))
        self.root = loaded_bakebook(monkeypatch, REPO / "bakefile.py", "d")
        monkeypatch.setattr(type(self.root), "ctx", SimpleNamespace(run=self._run))
        # a fresh checkout has no leaf .venv, so the root would record a `uv sync` too
        monkeypatch.setattr(type(self.root), "_sync_leaf", lambda *_: None)

    def _docker_ps(
        self, command: list[str], **_: object
    ) -> subprocess.CompletedProcess[str]:
        assert command[:5] == ["docker", "compose", "--project-name", "p", "ps"]
        return subprocess.CompletedProcess(command, 0, "\n".join(self.running), "")

    def _run(self, command: list[str], **_: object) -> None:
        if command[:2] == ["bake", "-C"]:
            command = [Path(command[2]).name, *command[3:]]
        line = " ".join(command)
        self.commands.append(line)
        for start, code in self.failing.items():
            if line.startswith(start):
                raise typer.Exit(code)

    def run(self, *running: str) -> None:
        """Run the chain while the services `running` are up."""
        self.running = running
        self.root.e2e(logical_date="2026-01-01", stage=Stage.site)

    @property
    def stops(self) -> list[str]:
        return [line for line in self.commands if "down" in line.split()]


@pytest.fixture
def chain(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Chain:
    """A chain whose three core leaves all have their service."""
    for service in CORE:
        declare(tmp_path, service)
    return Chain(monkeypatch, tmp_path)


STOPS = pytest.mark.parametrize(
    ("running", "stops"),
    [
        pytest.param((), [PROJECT_DOWN], id="all down"),
        pytest.param(("store", "postgres"), ["polaris down"], id="polaris down"),
        pytest.param(("store",), ["polaris down", "postgres down"], id="store up"),
        pytest.param(
            ("trino",),
            ["polaris down", "postgres down", "object-store down"],
            id="only trino up",
        ),
        pytest.param(("trino", *CORE[:2]), ["polaris down"], id="trino and part up"),
    ],
)


@STOPS
def test_the_run_starts_the_core_and_stops_only_what_was_down(
    chain: Chain, running: tuple[str, ...], stops: list[str]
) -> None:
    chain.run(*running)

    assert chain.commands[0] == "bake up"
    assert chain.stops == stops
    assert chain.commands[-len(stops) :] == stops


@STOPS
@pytest.mark.parametrize("failing", ["bake up", "site build"])
def test_a_failed_start_or_stage_stops_the_same_and_keeps_its_exit_code(
    chain: Chain, failing: str, running: tuple[str, ...], stops: list[str]
) -> None:
    chain.failing = {failing: 7}

    with pytest.raises(typer.Exit) as raised:
        chain.run(*running)

    assert raised.value.exit_code == 7
    assert chain.stops == stops


@pytest.mark.parametrize("others", [(), ("trino",)])
def test_a_core_already_up_is_neither_started_nor_stopped(
    chain: Chain, others: tuple[str, ...]
) -> None:
    chain.run(*CORE, *others)

    assert "bake up" not in chain.commands
    assert chain.stops == []


def test_a_core_leaf_without_a_service_yet_counts_as_up(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    declare(tmp_path, "store")
    chain = Chain(monkeypatch, tmp_path)

    chain.run("store")

    assert "bake up" not in chain.commands


def test_a_failed_stop_keeps_the_first_error_and_still_stops_the_other_leaves(
    chain: Chain, capsys: pytest.CaptureFixture[str]
) -> None:
    chain.failing = {"site build": 7, "polaris down": 3}

    with pytest.raises(typer.Exit) as raised:
        chain.run("store")

    assert raised.value.exit_code == 7
    assert chain.stops == ["polaris down", "postgres down"]
    assert "the run failed first" in capsys.readouterr().err


def test_a_failed_stop_fails_a_run_that_passed(chain: Chain) -> None:
    chain.failing = {"polaris down": 3}

    with pytest.raises(typer.Exit) as raised:
        chain.run("store")

    assert raised.value.exit_code == 3
    assert chain.stops == ["polaris down", "postgres down"]
