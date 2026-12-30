import os
from dataclasses import dataclass
from pathlib import Path

from object_store import ObjectStore
from platform_kit.compose import Compose
from platform_kit.images import env_file

COMPOSE_FILE = Path(__file__).parent / "compose.yaml"
PIN_FILE = Path(__file__).parent / "images.yaml"
SERVICE = "polaris"
CONTAINER_PORT = 8181
ROOT = "root"


def local_secret(name: str) -> str:
    """The fixed throwaway secret of a local login."""
    return f"{name}-local-secret"


@dataclass(frozen=True)
class PolarisCompose:
    """The Polaris of one Compose project, with the logins its Compose file takes."""

    project: str
    store: ObjectStore

    def _compose(self) -> Compose:
        return Compose(self.project, COMPOSE_FILE, env_file(PIN_FILE))

    def env(self) -> dict[str, str]:
        return {
            **os.environ,
            "POLARIS_DB_PASSWORD": local_secret("sa_polaris"),
            "POLARIS_ROOT_SECRET": local_secret(ROOT),
            "STORE_ROOT_USER": self.store.root_user,
            "STORE_ROOT_SECRET": self.store.root_secret,
        }

    def up_command(self) -> list[str]:
        return self._compose().up_command(SERVICE)

    def down_command(self) -> list[str]:
        return self._compose().down_command(volumes=False)

    def url(self) -> str:
        """Polaris on this computer, for example `http://127.0.0.1:55012`."""
        address = self._compose().address(SERVICE, CONTAINER_PORT, env=self.env())
        return f"http://{address}"
