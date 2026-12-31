"""`bake query`: what it runs, and stopping only the Trino it started; no Docker."""

import subprocess
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
import typer

from tests.helpers import REPO, loaded_bakebook, run_bake

CORE = ("store", "postgres", "polaris")


class Query:
    """`bake query` on the real root in Compose project `p`, recording each leaf command instead of running it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, folder: Path) -> None:
        self.commands: list[str] = []
        self.failing: dict[str, BaseException] = {}
        self.running: tuple[str, ...] = CORE
        self.principal = "sa-dbt"
        self.blocked: threading.Event | None = None
        self.out = folder / "out.json"
        monkeypatch.setattr(subprocess, "run", self._docker_ps)
        # keeps the command's lock file in this test's folder
        monkeypatch.setattr(tempfile, "tempdir", str(folder))
        monkeypatch.setenv("COMPOSE_PROJECT_NAME", "p")
        monkeypatch.setenv("LOCAL_AWS_CONFIG", str(folder / "aws-config"))
        self.root = loaded_bakebook(monkeypatch, REPO / "bakefile.py", "d")
        monkeypatch.setattr(type(self.root), "ctx", SimpleNamespace(run=self._run))
        # a fresh checkout has no leaf .venv, so the root would record a `uv sync` too
        monkeypatch.setattr(type(self.root), "_sync_leaf", lambda *_: None)

    def _docker_ps(
        self, command: list[str], **_: object
    ) -> subprocess.CompletedProcess[str]:
        if command[:2] == ["docker", "ps"]:
            assert "label=com.docker.compose.project=p" in command
            assert "label=com.docker.compose.service=trino" in command
            return subprocess.CompletedProcess(command, 0, f"{self.principal}\n", "")
        assert command[:5] == ["docker", "compose", "--project-name", "p", "ps"]
        return subprocess.CompletedProcess(command, 0, "\n".join(self.running), "")

    def _run(self, command: list[str], **_: object) -> None:
        assert command[:2] == ["bake", "-C"]
        line = " ".join([Path(command[2]).name, *command[3:]])
        self.commands.append(line)
        if line.startswith("trino query") and self.blocked:
            assert self.blocked.wait(10)
        for start, error in self.failing.items():
            if line.startswith(start):
                raise error

    def trino(self, principal: str | None = None, out: Path | None = None) -> None:
        options = {} if principal is None else {"principal": principal}
        sql = ["select 1", "select 2"]
        self.root.query_trino(sql=sql, out=out or self.out, **options)

    @property
    def trino_query(self) -> str:
        return f"trino query --sql select 1 --sql select 2 --out {self.out}"


@pytest.fixture
def query(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Query:
    return Query(monkeypatch, tmp_path)


def test_a_trino_that_is_down_is_started_and_stopped(query: Query) -> None:
    query.trino()

    assert query.commands == [
        "trino up --principal sa-dbt",
        query.trino_query,
        "trino down",
    ]


def test_a_running_trino_of_the_same_principal_is_used_and_left_running(
    query: Query,
) -> None:
    query.running = (*CORE, "trino")
    query.principal = "sa-trino"

    query.trino("sa-trino")

    assert query.commands == [query.trino_query]


def test_a_running_trino_of_another_principal_is_refused(
    query: Query, capsys: pytest.CaptureFixture[str]
) -> None:
    query.running = (*CORE, "trino")
    query.principal = "sa-trino"

    with pytest.raises(typer.Exit) as raised:
        query.trino()

    assert raised.value.exit_code == 1
    assert query.commands == []
    said = capsys.readouterr().err
    assert "running as sa-trino" in said
    assert "--principal sa-trino" in said
    assert "platform/trino down" in said


def test_the_leaf_gets_an_absolute_out(
    query: Query, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)

    query.trino(out=Path("out.json"))

    assert query.trino_query in query.commands


def test_a_missing_out_folder_fails_before_trino_starts(
    query: Query, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    with pytest.raises(typer.Exit) as raised:
        query.trino(out=tmp_path / "missing" / "out.json")

    assert raised.value.exit_code == 1
    assert query.commands == []
    assert "missing" in capsys.readouterr().err


def test_a_second_query_waits_for_the_first(query: Query) -> None:
    query.blocked = threading.Event()
    first, second = (threading.Thread(target=query.trino) for _ in range(2))
    first.start()
    second.start()
    second.join(1)
    during = list(query.commands)
    query.blocked.set()
    first.join(10)
    second.join(10)

    assert during == ["trino up --principal sa-dbt", query.trino_query]
    one = ["trino up --principal sa-dbt", query.trino_query, "trino down"]
    assert query.commands == one + one


@pytest.mark.parametrize("failing", ["trino up", "trino query"])
@pytest.mark.parametrize("error", [typer.Exit(7), KeyboardInterrupt()], ids=type)
def test_a_failure_or_ctrl_c_still_stops_the_trino_it_started(
    query: Query, failing: str, error: BaseException
) -> None:
    query.failing = {failing: error}

    with pytest.raises(type(error)) as raised:
        query.trino()

    assert raised.value is error
    assert query.commands[-1] == "trino down"


def test_a_failed_query_leaves_a_running_trino(query: Query) -> None:
    query.running = (*CORE, "trino")
    query.failing = {"trino query": typer.Exit(7)}

    with pytest.raises(typer.Exit):
        query.trino()

    assert "trino down" not in query.commands


def test_without_the_core_trino_is_not_started(
    query: Query, capsys: pytest.CaptureFixture[str]
) -> None:
    query.running = ("store",)

    with pytest.raises(typer.Exit) as raised:
        query.trino()

    assert raised.value.exit_code == 1
    assert query.commands == []
    assert "bake up" in capsys.readouterr().err


def test_postgres_runs_the_postgres_leaf(query: Query) -> None:
    query.root.query_postgres(sql=["select 1"], out=query.out)

    assert query.commands == [f"postgres query --sql select 1 --out {query.out}"]


@pytest.mark.parametrize("engine", ["trino", "postgres"])
def test_the_root_has_the_command(engine: str) -> None:
    code, output = run_bake("query", engine, "--help")

    assert code == 0, output
    assert "--sql" in output
    assert "--out" in output
    assert ("--principal" in output) == (engine == "trino")
