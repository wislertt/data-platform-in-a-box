"""`bake e2e`: the stage list, and stopping only what the run started; no Docker."""

import fcntl
import json
import re
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import typer
from platform_kit.compose import current_project, env_code

from scripts.bakefile import stages
from scripts.bakefile.stages import (
    CORE_SERVICES,
    Orchestrator,
    Stage,
    stages_to_run,
)
from tests.helpers import REPO, loaded_bakebook, run_bake

PROJECT_DOWN = "docker compose --project-name p down"
CORE = ("store", "postgres", "polaris")
TRINO_URL = "http://127.0.0.1:55012"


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
    """`bake e2e STAGE` on the real root in Compose project `p`, recording each command instead of running it."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        root: Path,
        env: str = "d",
        project: str | None = "p",
    ) -> None:
        self.commands: list[str] = []
        self.run_options: dict[str, dict[str, Any]] = {}
        self.trino_url = TRINO_URL
        self.failing: dict[str, BaseException] = {}
        self.running: tuple[str, ...] = ()
        self.principal = "sa-trino"
        self.lock = root / "p-query-trino.lock"
        self.locked: dict[str, bool] = {}
        # what the run wrote for Airflow to read
        self.handed: dict[str, Any] = {}
        # without a name of its own the root names one after `env` and the worktree
        self.project = project or current_project(env_code(env), REPO)
        compose_files = stages.compose_files
        monkeypatch.setattr(
            stages,
            "compose_files",
            lambda leaf: compose_files(root / leaf.relative_to(REPO)),
        )
        self._real_run = subprocess.run
        monkeypatch.setattr(subprocess, "run", self._docker)
        # keeps the lock on Trino in this test's folder
        monkeypatch.setattr(tempfile, "tempdir", str(root))
        if project:
            monkeypatch.setenv("COMPOSE_PROJECT_NAME", project)
        else:
            monkeypatch.delenv("COMPOSE_PROJECT_NAME", raising=False)
        monkeypatch.setenv("LOCAL_AWS_CONFIG", str(root / "aws-config"))
        self.root = loaded_bakebook(monkeypatch, REPO / "bakefile.py", env)
        ctx = SimpleNamespace(run=self._run, dry_run=False)
        monkeypatch.setattr(type(self.root), "ctx", ctx)
        # a fresh checkout has no leaf .venv, so the root would record a `uv sync` too
        monkeypatch.setattr(type(self.root), "_sync_leaf", lambda *_: None)

    def _docker(
        self, command: list[str], **options: Any
    ) -> subprocess.CompletedProcess[str]:
        # the root asks git where the worktree is, to name its project
        if command[0] == "git":
            return self._real_run(command, **options)
        if command[:2] == ["docker", "ps"]:
            return subprocess.CompletedProcess(command, 0, f"{self.principal}\n", "")
        assert command[:4] == ["docker", "compose", "--project-name", self.project]
        if "port" in command:
            assert "store" in command
            return subprocess.CompletedProcess(command, 0, "127.0.0.1:9000\n", "")
        assert command[4] == "ps"
        return subprocess.CompletedProcess(command, 0, "\n".join(self.running), "")

    def _trino_is_locked(self) -> bool:
        with self.lock.open("a") as file:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
        return False

    def _run(self, command: list[str], **options: Any) -> SimpleNamespace:
        if command[:2] == ["bake", "-C"]:
            command = [Path(command[2]).name, *command[3:]]
        line = " ".join(command)
        self.commands.append(line)
        self.run_options[line] = options
        self.locked[line] = self._trino_is_locked()
        if command[:2] == ["orchestration", "dags-test"]:
            self.handed = json.loads(Path(options_of(line)["--steps"]).read_text())
        for start, error in self.failing.items():
            if line.startswith(start):
                raise error
        return SimpleNamespace(stdout=f"{self.trino_url}\n")

    def run(
        self,
        *running: str,
        stage: Stage = Stage.site,
        orchestrator: Orchestrator = Orchestrator.bake,
    ) -> None:
        """Run the chain while the services `running` are up."""
        self.running = running
        self.root.e2e(logical_date="2026-01-01", stage=stage, orchestrator=orchestrator)

    def names(self) -> list[str]:
        """Each command's leaf and name, without its options."""
        return [line.split(" --")[0] for line in self.commands]

    @property
    def stops(self) -> list[str]:
        return [line for line in self.commands if "down" in line.split()]


@pytest.fixture
def chain(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Chain:
    """A chain whose three core leaves all have their service."""
    for service in CORE:
        declare(tmp_path, service)
    return Chain(monkeypatch, tmp_path)


def trino_stop(running: tuple[str, ...]) -> list[str]:
    """The stop of the Trino `5-site` starts when none of `running` is one."""
    return [] if "trino" in running else ["trino down"]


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
    assert chain.stops == trino_stop(running) + stops
    assert chain.commands[-len(stops) :] == stops


@STOPS
@pytest.mark.parametrize("failing", ["bake up", "site build"])
def test_a_failed_start_or_stage_stops_the_same_and_keeps_its_exit_code(
    chain: Chain, failing: str, running: tuple[str, ...], stops: list[str]
) -> None:
    chain.failing = {failing: typer.Exit(7)}

    with pytest.raises(typer.Exit) as raised:
        chain.run(*running)

    assert raised.value.exit_code == 7
    own = trino_stop(running) if failing == "site build" else []
    assert chain.stops == own + stops


@pytest.mark.parametrize("others", [(), ("trino",)])
def test_a_core_already_up_is_neither_started_nor_stopped(
    chain: Chain, others: tuple[str, ...]
) -> None:
    chain.run(*CORE, *others)

    assert "bake up" not in chain.commands
    assert chain.stops == trino_stop(others)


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
    chain.failing = {"site build": typer.Exit(7), "polaris down": typer.Exit(3)}

    with pytest.raises(typer.Exit) as raised:
        chain.run("store")

    assert raised.value.exit_code == 7
    assert chain.stops == ["trino down", "polaris down", "postgres down"]
    assert "the run failed first" in capsys.readouterr().err


def test_airflow_is_refused_for_a_run_without_2_batch(
    chain: Chain, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(typer.Exit) as raised:
        chain.run(*CORE, stage=Stage.site, orchestrator=Orchestrator.airflow)

    assert raised.value.exit_code == 1
    assert chain.commands == []
    assert "--orchestrator airflow" in capsys.readouterr().err


def test_a_failed_stop_fails_a_run_that_passed(chain: Chain) -> None:
    chain.failing = {"polaris down": typer.Exit(3)}

    with pytest.raises(typer.Exit) as raised:
        chain.run("store")

    assert raised.value.exit_code == 3
    assert chain.stops == ["trino down", "polaris down", "postgres down"]


SITE_COMMANDS = ["trino up", "site export", "trino down", "site build"]
BATCH_JOBS = [
    "payments-service simulate",
    "batch-ingest land-oltp",
    "batch-ingest land-ecb",
]


def options_of(line: str) -> dict[str, str]:
    """The `--name value` pairs of a recorded command."""
    words = line.split()
    return dict(zip(words[2::2], words[3::2], strict=True))


def test_the_batch_stage_lands_the_day_then_builds_it_on_a_trino_of_its_own(
    chain: Chain,
) -> None:
    chain.run(*CORE, stage=Stage.batch)

    assert chain.names() == [
        *BATCH_JOBS,
        "trino up",
        "trino address",
        "dbt build-day",
        "payments-service finish-day",
        "trino down",
    ]
    simulate, land_oltp, land_ecb, up, _, build_day, finish_day, _ = chain.commands
    loaded_at = options_of(land_oltp)["--loaded-at"]
    day = {"--logical-date": "2026-01-01"}
    assert options_of(simulate) == day | {"--seed": "42"}
    assert options_of(land_oltp) == day | {"--loaded-at": loaded_at}
    # no source: the leaf's default is the ECB data API
    assert options_of(land_ecb) == day | {"--loaded-at": loaded_at}
    assert options_of(up) == {"--principal": "sa-dbt"}
    assert options_of(build_day) == day | {
        "--loaded-at": loaded_at,
        "--trino-url": TRINO_URL,
    }
    assert options_of(finish_day) == day


@pytest.mark.parametrize(
    ("source", "passed"),
    [
        pytest.param("rates.csv", "{cwd}/rates.csv", id="file"),
        pytest.param("https://rates.test/exr", "https://rates.test/exr", id="url"),
    ],
)
def test_the_seed_and_the_ecb_source_reach_their_jobs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, source: str, passed: str
) -> None:
    monkeypatch.setenv("SIMULATOR_SEED", "7")
    monkeypatch.setenv("ECB_SOURCE", source)
    chain = Chain(monkeypatch, tmp_path)
    monkeypatch.chdir(tmp_path)

    chain.run(*CORE, stage=Stage.batch)

    simulate, _, land_ecb, *_ = chain.commands
    assert options_of(simulate)["--seed"] == "7"
    assert options_of(land_ecb)["--source"] == passed.format(cwd=tmp_path.resolve())


def test_the_address_is_captured_in_the_environment_of_the_trino_leaf(
    chain: Chain,
) -> None:
    chain.run(*CORE, stage=Stage.batch)

    asked = chain.run_options["trino address"]
    assert asked["capture_output"] is True
    assert asked["env"] == chain.run_options["trino up --principal sa-dbt"]["env"]


def test_an_empty_address_is_refused_before_dbt_builds_on_duckdb(
    chain: Chain, capsys: pytest.CaptureFixture[str]
) -> None:
    chain.trino_url = ""

    with pytest.raises(typer.Exit) as raised:
        chain.run(*CORE, stage=Stage.batch)

    assert raised.value.exit_code == 1
    assert "no address" in capsys.readouterr().err
    assert chain.names() == [*BATCH_JOBS, "trino up", "trino address", "trino down"]


def test_the_batch_stage_leaves_a_trino_that_was_running(chain: Chain) -> None:
    chain.principal = "sa-dbt"
    chain.run(*CORE, "trino", stage=Stage.batch)

    assert chain.names() == [
        *BATCH_JOBS,
        "trino address",
        "dbt build-day",
        "payments-service finish-day",
    ]


def test_a_trino_of_another_principal_is_refused_before_anything_runs(
    chain: Chain, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(typer.Exit) as raised:
        chain.run(*CORE, "trino", stage=Stage.batch)

    assert raised.value.exit_code == 1
    assert chain.commands == []
    said = capsys.readouterr().err
    assert "running as sa-trino" in said
    assert "platform/trino down" in said


@pytest.mark.parametrize(
    "failing",
    ["trino up", "trino address", "dbt build-day", "payments-service finish-day"],
)
@pytest.mark.parametrize("error", [typer.Exit(7), KeyboardInterrupt()], ids=type)
def test_a_failure_or_ctrl_c_still_stops_the_trino_the_stage_started(
    chain: Chain, failing: str, error: BaseException
) -> None:
    chain.failing = {failing: error}

    with pytest.raises(type(error)) as raised:
        chain.run(*CORE, stage=Stage.batch)

    assert raised.value is error
    assert chain.stops == ["trino down"]


@pytest.mark.parametrize("running", [(), ("trino",)])
@pytest.mark.parametrize("error", [typer.Exit(7), KeyboardInterrupt()], ids=type)
def test_a_day_whose_build_fails_is_not_finished(
    chain: Chain, running: tuple[str, ...], error: BaseException
) -> None:
    chain.principal = "sa-dbt"
    chain.failing = {"dbt build-day": error}

    with pytest.raises(type(error)):
        chain.run(*CORE, *running, stage=Stage.batch)

    assert "dbt build-day" in chain.names()
    assert "payments-service finish-day" not in chain.names()


def test_a_failed_build_leaves_a_trino_that_was_running(chain: Chain) -> None:
    chain.principal = "sa-dbt"
    chain.failing = {"dbt build-day": typer.Exit(7)}

    with pytest.raises(typer.Exit):
        chain.run(*CORE, "trino", stage=Stage.batch)

    assert chain.stops == []


@pytest.mark.parametrize("failing", [1, 2])
def test_a_failed_landing_starts_no_later_step(chain: Chain, failing: int) -> None:
    chain.failing = {BATCH_JOBS[failing]: typer.Exit(7)}

    with pytest.raises(typer.Exit):
        chain.run(*CORE, stage=Stage.batch)

    assert chain.names() == BATCH_JOBS[: failing + 1]


def test_trino_stops_before_the_core_the_run_started(chain: Chain) -> None:
    chain.run(stage=Stage.batch)

    assert chain.commands[0] == "bake up"
    assert chain.stops == ["trino down", PROJECT_DOWN]


def test_no_query_can_stop_trino_under_the_batch_stage(chain: Chain) -> None:
    chain.run(*CORE, stage=Stage.batch)

    assert all(chain.locked.values())


def test_the_site_stage_exports_on_a_trino_of_its_own_then_builds_without_it(
    chain: Chain,
) -> None:
    chain.run(*CORE)

    assert chain.names() == SITE_COMMANDS
    up, export, _, build = chain.commands
    assert options_of(up) == {"--principal": "sa-trino"}
    location = {
        "--exp-bucket": "bkt-d-pay-exp-site-k3f9",
        "--s3-endpoint": "http://store:9000",
        "--network": "p_default",
    }
    assert options_of(export) == location | {"--trino-url": "http://trino:8080"}
    built = options_of(build)
    assert built.pop("--out").endswith("data-platform/consumer/site/build/p")
    assert built == location
    assert chain.locked[up] and chain.locked[export] and chain.locked["trino down"]


def test_the_site_stage_leaves_a_trino_that_was_running(chain: Chain) -> None:
    chain.run(*CORE, "trino")

    assert chain.names() == ["site export", "site build"]


def test_the_site_stage_refuses_a_trino_of_another_principal(
    chain: Chain, capsys: pytest.CaptureFixture[str]
) -> None:
    chain.principal = "sa-dbt"

    with pytest.raises(typer.Exit) as raised:
        chain.run(*CORE, "trino")

    assert raised.value.exit_code == 1
    assert chain.commands == []
    assert "running as sa-dbt, not sa-trino" in capsys.readouterr().err


@pytest.mark.parametrize("failing", ["trino up", "site export"])
@pytest.mark.parametrize("error", [typer.Exit(7), KeyboardInterrupt()], ids=type)
def test_a_failed_export_or_ctrl_c_stops_trino_and_builds_nothing(
    chain: Chain, failing: str, error: BaseException
) -> None:
    chain.failing = {failing: error}

    with pytest.raises(type(error)) as raised:
        chain.run(*CORE)

    assert raised.value is error
    assert chain.stops == ["trino down"]
    assert "site build" not in chain.names()


def handed_steps(chain: Chain) -> list[str]:
    """What Airflow was handed, each step as the line the default path would record."""
    values = {"{logical_date}": "2026-01-01", "{trino_url}": TRINO_URL}
    return [
        " ".join([Path(step["leaf"]).name, *(values.get(a, a) for a in step["args"])])
        for step in chain.handed["steps"]
    ]


def without_loaded_at(lines: list[str]) -> list[str]:
    """`lines` with each run's own clock read blanked."""
    return [re.sub(r"(--loaded-at) \S+", r"\1 T", line) for line in lines]


@pytest.mark.parametrize("running", [(), ("trino",)])
def test_airflow_is_handed_the_commands_the_default_path_runs(
    chain: Chain, running: tuple[str, ...]
) -> None:
    chain.principal = "sa-dbt"
    chain.run(*CORE, *running, stage=Stage.batch)
    default = [x for x in chain.commands if x != "trino address"]
    chain.commands.clear()

    chain.run(*CORE, *running, stage=Stage.batch, orchestrator=Orchestrator.airflow)

    assert without_loaded_at(handed_steps(chain)) == without_loaded_at(default)
    assert Path(chain.handed["trino"]).name == "trino"


def test_airflow_gets_the_date_to_run_and_runs_in_place_of_the_steps(
    chain: Chain,
) -> None:
    chain.run(*CORE, stage=Stage.batch, orchestrator=Orchestrator.airflow)

    # the second `down` is the guard for a DAG that never reached its own
    assert chain.names() == ["orchestration dags-test", "trino down"]
    assert options_of(chain.commands[0])["--logical-date"] == "2026-01-01"
    assert all(chain.locked.values())


def test_airflow_keeps_each_environments_runs_apart(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for service in CORE:
        declare(tmp_path, service)
    environments = []
    for env in ("d", "n"):
        chain = Chain(monkeypatch, tmp_path, env=env, project=None)

        chain.run(*CORE, stage=Stage.batch, orchestrator=Orchestrator.airflow)

        environments.append(options_of(chain.commands[0])["--project"].split("-")[1])

    assert environments == ["d", "n"]


@pytest.mark.parametrize("error", [typer.Exit(7), KeyboardInterrupt()], ids=type)
def test_a_failed_airflow_run_or_ctrl_c_still_stops_the_trino_the_stage_started(
    chain: Chain, error: BaseException
) -> None:
    chain.failing = {"orchestration dags-test": error}

    with pytest.raises(type(error)) as raised:
        chain.run(*CORE, stage=Stage.batch, orchestrator=Orchestrator.airflow)

    assert raised.value is error
    assert chain.stops == ["trino down"]


def test_a_failed_airflow_run_leaves_a_trino_that_was_running(chain: Chain) -> None:
    chain.principal = "sa-dbt"
    chain.failing = {"orchestration dags-test": typer.Exit(7)}

    with pytest.raises(typer.Exit):
        chain.run(*CORE, "trino", stage=Stage.batch, orchestrator=Orchestrator.airflow)

    assert chain.stops == []


@pytest.mark.parametrize(
    "source",
    ["https://me:secret@rates.test/exr", "https://rates.test/exr?token=secret"],
)
def test_airflow_refuses_a_source_that_could_carry_a_login(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    source: str,
) -> None:
    monkeypatch.setenv("ECB_SOURCE", source)
    chain = Chain(monkeypatch, tmp_path)

    with pytest.raises(typer.Exit) as raised:
        chain.run(*CORE, stage=Stage.batch, orchestrator=Orchestrator.airflow)

    assert raised.value.exit_code == 1
    assert chain.commands == []
    said = capsys.readouterr().err
    assert "ECB_SOURCE" in said and "secret" not in said
