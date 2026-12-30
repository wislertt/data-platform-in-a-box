import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from platform_kit.compose import Compose
from platform_kit.images import env_file

from object_store.store import (
    CONSOLE_CONTAINER_PORT,
    S3_CONTAINER_PORT,
    S3_SERVICE,
    ObjectStore,
)

PIN_FILE = Path(__file__).parent / "images.yaml"
ENV_FILE = env_file(PIN_FILE)
TOOLS_SERVICE = "store-tools"
IN_NETWORK_S3_ENDPOINT = f"http://{S3_SERVICE}:{S3_CONTAINER_PORT}"


class StoreToolError(Exception):
    """What the store's tools container said when a script failed."""


@dataclass(frozen=True)
class StoreCompose:
    """The Compose commands of one object store, with the root keys its Compose file takes."""

    project: str
    store: ObjectStore

    def _compose(self) -> Compose:
        return Compose(self.project, self.store.compose_file, ENV_FILE)

    def env(self) -> dict[str, str]:
        return {
            **os.environ,
            "STORE_ROOT_USER": self.store.root_user,
            "STORE_ROOT_SECRET": self.store.root_secret,
        }

    def up_command(self) -> list[str]:
        return self._compose().up_command(S3_SERVICE)

    def down_command(self, volumes: bool) -> list[str]:
        return self._compose().down_command(volumes)

    def run_tool(self, script: str, *args: str, stdin: str = "") -> str:
        """What the shell `script` printed in the store's tools container; a secret goes in `stdin`, never in `args`."""
        result = subprocess.run(
            self._compose().command(
                "run", "--rm", "--no-deps", "-T", "--entrypoint", "sh",
                TOOLS_SERVICE, "-c", script, "sh", *args,
            ),
            input=stdin,
            env=self.env(),
            capture_output=True,
            encoding="utf-8",
            check=False,
        )  # fmt: skip
        if result.returncode != 0:
            said = result.stderr.strip()
            for secret in filter(None, (stdin.strip(), self.store.root_secret)):
                said = said.replace(secret, "***")
            raise StoreToolError(f"setting up {self.store.name} failed: {said}")
        return result.stdout

    def s3_address(self) -> str:
        """The `host:port` Compose bound to the store's S3 port, for example `127.0.0.1:55012`."""
        return self._address(S3_CONTAINER_PORT)

    def console_url(self) -> str | None:
        """The store's web console, or None when the store has none."""
        if self.store.console_path is None:
            return None
        return (
            f"http://{self._address(CONSOLE_CONTAINER_PORT)}{self.store.console_path}"
        )

    def _address(self, container_port: int) -> str:
        return self._compose().address(S3_SERVICE, container_port, env=self.env())
