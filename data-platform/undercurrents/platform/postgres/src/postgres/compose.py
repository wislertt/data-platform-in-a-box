import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from platform_kit.compose import Compose
from platform_kit.images import env_file

COMPOSE_FILE = Path(__file__).parent / "compose.yaml"
PIN_FILE = Path(__file__).parent / "images.yaml"
SERVICE = "postgres"
CONTAINER_PORT = 5432
SUPERUSER = "postgres"


def local_secret(name: str) -> str:
    """The fixed throwaway password of a local login."""
    return f"{name}-local-secret"


class PsqlError(Exception):
    """What psql said when a script failed."""


@dataclass(frozen=True)
class PostgresCompose:
    """The Postgres of one Compose project, reached with Compose and the `psql` in its container."""

    project: str

    def _compose(self) -> Compose:
        return Compose(self.project, COMPOSE_FILE, env_file(PIN_FILE))

    def env(self) -> dict[str, str]:
        return {**os.environ, "POSTGRES_PASSWORD": local_secret(SUPERUSER)}

    def up_command(self) -> list[str]:
        return self._compose().up_command(SERVICE)

    def down_command(self, volumes: bool) -> list[str]:
        return self._compose().down_command(volumes)

    def address(self) -> str:
        """The `host:port` Compose bound to Postgres, for example `127.0.0.1:55012`."""
        return self._compose().address(SERVICE, CONTAINER_PORT, env=self.env())

    def psql(
        self, script: str, *options: str, database: str, user: str = SUPERUSER
    ) -> str:
        """Run `script` in the container's `psql` and return what it printed."""
        # the script goes over stdin, so nothing in it shows in a process's arguments
        result = subprocess.run(
            self._compose().command(
                "exec", "-T", "-e", "PGCLIENTENCODING=UTF8", SERVICE,
                "psql", "--no-psqlrc", "--quiet", "--set", "ON_ERROR_STOP=1",
                "--username", user, "--dbname", database, *options,
            ),
            input=script,
            env=self.env(),
            capture_output=True,
            encoding="utf-8",
            check=False,
        )  # fmt: skip
        if result.returncode != 0:
            raise PsqlError(result.stderr.strip())
        return result.stdout
