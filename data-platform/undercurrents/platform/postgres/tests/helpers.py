import os
import subprocess
import uuid
from pathlib import Path

from platform_kit.compose import Compose
from platform_kit.images import env_file

from postgres import PIN_FILE, PostgresCompose
from postgres.compose import COMPOSE_FILE, SERVICE, local_secret

LEAF = Path(__file__).parent.parent
REPO = LEAF.parents[3]


def new_project() -> str:
    """A Compose project of a test's own, so it never touches the developer's containers."""
    return f"dpbox-test-{uuid.uuid4().hex[:6]}"


def bake(*args: str, project: str) -> subprocess.CompletedProcess[str]:
    """Run the leaf's `bake` as a developer would, outside this test's venv, in `project`."""
    dropped = {"VIRTUAL_ENV", "COMPOSE_PROJECT_NAME"}
    env = {k: v for k, v in os.environ.items() if k not in dropped}
    return subprocess.run(
        ["bake", *args],
        cwd=LEAF,
        env=env | {"COMPOSE_PROJECT_NAME": project},
        capture_output=True,
        text=True,
        check=False,
    )


def bake_ok(*args: str, project: str) -> str:
    result = bake(*args, project=project)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout + result.stderr


def compose(
    project: str, *args: str, script: str = "", env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """A Compose command of the leaf's own file in `project`."""
    postgres = PostgresCompose(project)
    return subprocess.run(
        Compose(project, COMPOSE_FILE, env_file(PIN_FILE)).command(*args),
        input=script,
        env=postgres.env() | (env or {}),
        capture_output=True,
        text=True,
        check=False,
    )


def psql_over_network(
    project: str, user: str, database: str, sql: str
) -> subprocess.CompletedProcess[str]:
    """`sql` as `user` from another container, which has to log in with the user's password."""
    return compose(
        project,
        *["run", "--rm", "--no-deps", "-T", "--env", "PGPASSWORD", SERVICE],
        *["psql", "--no-psqlrc", "--tuples-only", "--no-align"],
        *["--set", "ON_ERROR_STOP=1", "--host", SERVICE],
        *["--username", user, "--dbname", database],
        script=sql,
        env={"PGPASSWORD": local_secret(user)},
    )
