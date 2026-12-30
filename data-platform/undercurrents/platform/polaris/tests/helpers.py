import os
import subprocess
import tempfile
import uuid
from pathlib import Path

from object_store import DEFAULT_OBJECT_STORE, ObjectStore, StoreCompose, get_store
from platform_kit.images import env_file
from pyiceberg.catalog.rest import RestCatalog
from pyiceberg.io import FileIO
from pyiceberg.typedef import EMPTY_DICT, Properties

from polaris import PIN_FILE, PolarisCompose, local_secret

LEAF = Path(__file__).parent.parent
REPO = LEAF.parents[3]
CATALOG = "pay"


def new_project() -> str:
    """A Compose project of a test's own, so it never touches the developer's containers."""
    return f"dpbox-test-{uuid.uuid4().hex[:6]}"


# keeps test runs from rewriting the developer's own .aws/config
LOCAL_AWS_CONFIG = Path(tempfile.gettempdir()) / f"{new_project()}-aws" / "config"


def store_under_test() -> ObjectStore:
    return get_store(os.environ.get("OBJECT_STORE", DEFAULT_OBJECT_STORE))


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


def compose(project: str, *args: str) -> str:
    """What a Compose command of the leaf's own file prints in `project`."""
    polaris = PolarisCompose(project, store_under_test())
    command = ["docker", "compose", "--project-name", project]
    command += ["--env-file", str(env_file(PIN_FILE))]
    command += ["--file", str(LEAF / "src/polaris/compose.yaml"), *args]
    result = subprocess.run(
        command, env=polaris.env(), capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


class HostCatalog(RestCatalog):
    """Polaris names the store by its in-network address; this computer reaches it on a published port."""

    host_s3_endpoint = ""

    def _load_file_io(
        self, properties: Properties = EMPTY_DICT, location: str | None = None
    ) -> FileIO:
        return super()._load_file_io(
            {**properties, "s3.endpoint": self.host_s3_endpoint}, location
        )


def catalog(project: str, principal: str) -> HostCatalog:
    """The catalog as `principal` would reach it, with the storage credentials Polaris vends."""
    url = PolarisCompose(project, store_under_test()).url()
    rest = HostCatalog(
        principal,
        uri=f"{url}/api/catalog",
        warehouse=CATALOG,
        credential=f"{principal}:{local_secret(principal)}",
        scope="PRINCIPAL_ROLE:ALL",
        **{
            "oauth2-server-uri": f"{url}/api/catalog/v1/oauth/tokens",
            "header.X-Iceberg-Access-Delegation": "vended-credentials",
        },
    )
    store = StoreCompose(project, store_under_test())
    rest.host_s3_endpoint = f"http://{store.s3_address()}"
    return rest
