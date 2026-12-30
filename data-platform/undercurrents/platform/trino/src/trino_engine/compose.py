import os
from dataclasses import dataclass
from pathlib import Path

from platform_kit.compose import Compose, service_running
from platform_kit.images import env_file
from polaris import local_secret

COMPOSE_FILE = Path(__file__).parent / "compose.yaml"
PIN_FILE = Path(__file__).parent / "images.yaml"
SERVICE = "trino"
CONTAINER_PORT = 8080


@dataclass(frozen=True)
class TrinoCompose:
    """The Trino of one Compose project."""

    project: str

    def _compose(self) -> Compose:
        return Compose(self.project, COMPOSE_FILE, env_file(PIN_FILE))

    def env(self, principal: str = "") -> dict[str, str]:
        """The environment of a Compose command; `principal` is who a started Trino reads and writes as."""
        credential = f"{principal}:{local_secret(principal)}" if principal else ""
        return {
            **os.environ,
            "TRINO_CREDENTIAL": credential,
            "TRINO_PRINCIPAL": principal,
        }

    def up_command(self) -> list[str]:
        """Compose recreates a running Trino when the principal in its environment differs."""
        return self._compose().up_command(SERVICE)

    def down_command(self) -> list[str]:
        return self._compose().down_command(volumes=False)

    def running(self) -> bool:
        return service_running(self.project, SERVICE)

    def address(self) -> str:
        """Trino on this computer, for example `http://127.0.0.1:55012`."""
        address = self._compose().address(SERVICE, CONTAINER_PORT, env=self.env())
        return f"http://{address}"
