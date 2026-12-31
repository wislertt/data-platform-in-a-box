import importlib.util
import os
import signal
import subprocess
import sys
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Any

import pytest
from bake import strip_ansi

REPO = Path(__file__).parents[1]
BAKE_HOME = tempfile.TemporaryDirectory(prefix="dpbox-test-home-")
# seconds to read the rest of the output after the kill
KILL_WAIT = 5


def bake_env(
    env: dict[str, str] | None = None, unset: tuple[str, ...] = ()
) -> dict[str, str]:
    """The environment of a `bake` process outside this test's venv and Compose project, with a home folder of this test run, so its locks stay out of the user's."""
    home = Path.home()
    tool_folders = {
        "DOCKER_CONFIG": home / ".docker",
        "MISE_STATE_DIR": home / ".local/state/mise",
        "XDG_CACHE_HOME": home / ".cache",
        "XDG_CONFIG_HOME": home / ".config",
        "XDG_DATA_HOME": home / ".local/share",
    }
    dropped = {"VIRTUAL_ENV", "COMPOSE_PROJECT_NAME", *unset}
    return (
        {name: str(folder) for name, folder in tool_folders.items()}
        | {name: value for name, value in os.environ.items() if name not in dropped}
        | {"HOME": BAKE_HOME.name}
        | (env or {})
    )


def kill_tree(root: int) -> None:
    """SIGKILL the process group of `root` and of every process under it: `ctx.run` starts each command in a session of its own."""
    listed = subprocess.run(
        ["ps", "-A", "-o", "pid=,ppid=,pgid="],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    rows = [[int(word) for word in line.split()] for line in listed.splitlines()]
    tree = {root}
    while found := {pid for pid, parent, _ in rows if parent in tree} - tree:
        tree |= found
    for group in {root} | {group for pid, _, group in rows if pid in tree}:
        # macOS answers "not permitted" for a group of zombies
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(group, signal.SIGKILL)


def run_bake(
    *args: str,
    env: dict[str, str] | None = None,
    unset: tuple[str, ...] = (),
    time_limit: float | None = None,
) -> tuple[int, str]:
    """Run root `bake` as a developer would, in `bake_env`; return its exit code and output, without colours. Past `time_limit` seconds it is killed with everything it started."""
    process = subprocess.Popen(
        ["bake", *args],
        cwd=REPO,
        env=bake_env(env, unset),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        # a group of its own, so the kill reaches its children; without a limit, Ctrl-C must too
        start_new_session=time_limit is not None,
    )

    def kill() -> None:
        if time_limit is None:
            process.kill()
        else:
            kill_tree(process.pid)

    note = ""
    try:
        stdout, stderr = process.communicate(timeout=time_limit)
    except subprocess.TimeoutExpired:
        kill()
        try:
            stdout, stderr = process.communicate(timeout=KILL_WAIT)
        except subprocess.TimeoutExpired as held:
            # a process the kill missed holds the pipes; what they gave is bytes, despite `text`
            stdout, stderr = (
                str(part or b"", errors="replace")
                for part in (held.stdout, held.stderr)
            )
            process.wait()
        note = f"\nbake {' '.join(args)} did not end within {time_limit} s"
    except BaseException:
        kill()
        raise
    return process.returncode, strip_ansi(stdout + stderr) + note


def loaded_bakebook(
    monkeypatch: pytest.MonkeyPatch, path: Path, env: str | None
) -> Any:
    """The `bakebook` a bakefile at `path` gives with `ENV` set to `env`, or unset."""
    if env is None:
        monkeypatch.delenv("ENV", raising=False)
    else:
        monkeypatch.setenv("ENV", env)
    spec = importlib.util.spec_from_file_location(
        f"bakefile_{path.parent.name}_{env}", path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # pydantic looks its generic models' module up in sys.modules
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module.bakebook
