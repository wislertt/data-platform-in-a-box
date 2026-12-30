import json
import os
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any

from polaris import local_secret

LEAF = Path(__file__).parent.parent
REPO = LEAF.parents[3]


def new_project() -> str:
    """A Compose project of a test's own, so it never touches the developer's containers."""
    return f"dpbox-test-{uuid.uuid4().hex[:6]}"


# keeps test runs from rewriting the developer's own .aws/config
LOCAL_AWS_CONFIG = Path(tempfile.gettempdir()) / f"{new_project()}-aws" / "config"


def bake(
    *args: str, project: str, cwd: Path = LEAF
) -> subprocess.CompletedProcess[str]:
    """Run `bake` as a developer would, outside this test's venv, in `project`."""
    dropped = {"VIRTUAL_ENV", "COMPOSE_PROJECT_NAME"}
    env = {k: v for k, v in os.environ.items() if k not in dropped}
    return subprocess.run(
        ["bake", *args],
        cwd=cwd,
        env=env
        | {
            "COMPOSE_PROJECT_NAME": project,
            "LOCAL_AWS_CONFIG": str(LOCAL_AWS_CONFIG),
        },
        capture_output=True,
        text=True,
        check=False,
    )


def bake_ok(*args: str, project: str, cwd: Path = LEAF) -> str:
    result = bake(*args, project=project, cwd=cwd)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout + result.stderr


def query(project: str, folder: Path, *sqls: str) -> list[dict[str, Any]]:
    """The leaf's `query` on the running Trino."""
    out = folder / "out.json"
    statements = [word for sql in sqls for word in ("--sql", sql)]
    bake_ok("query", *statements, "--out", str(out), project=project)
    return json.loads(out.read_text())


def refused(project: str, folder: Path, sql: str) -> str:
    """What the leaf's `query` prints when it refuses `sql`."""
    out = folder / "refused.json"
    result = bake("query", "--sql", sql, "--out", str(out), project=project)
    printed = result.stdout + result.stderr
    assert result.returncode == 1, printed
    assert not out.exists()
    assert "Traceback" not in printed
    for name in ("sa-dbt", "sa-trino", "sa-spark", "root"):
        assert local_secret(name) not in printed
    return printed


def trino_containers(project: str) -> list[str]:
    """The ids of `project`'s Trino containers, running or not."""
    result = subprocess.run(
        ["docker", "ps", "--all", "--quiet"]
        + ["--filter", f"label=com.docker.compose.project={project}"]
        + ["--filter", "label=com.docker.compose.service=trino"],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.split()
