import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest
from bake import strip_ansi

REPO = Path(__file__).parents[1]
BAKE_HOME = tempfile.TemporaryDirectory(prefix="dpbox-test-home-")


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


def run_bake(
    *args: str, env: dict[str, str] | None = None, unset: tuple[str, ...] = ()
) -> tuple[int, str]:
    """Run root `bake` as a developer would, in `bake_env`; return its exit code and output, without colours."""
    result = subprocess.run(
        ["bake", *args],
        cwd=REPO,
        env=bake_env(env, unset),
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, strip_ansi(result.stdout + result.stderr)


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
