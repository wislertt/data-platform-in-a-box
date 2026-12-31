from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import typer
from bake import command, console
from bakelib import EnvBakebook, EnvBakebooks, GcpLandingZoneEnv, PythonSpace
from platform_kit.compose import current_project, env_code
from platform_kit.images import write_env
from platform_kit.naming import load_platform_config

from polaris import PIN_FILE, PolarisCompose, PolarisError, setup


@contextmanager
def polaris_errors_exit() -> Generator[None]:
    """Print what Polaris refused, with no traceback, and exit 1."""
    try:
        yield
    except PolarisError as error:
        console.error(str(error), markup=False)
        raise typer.Exit(1) from error


class BasePolarisBakebook(EnvBakebook[GcpLandingZoneEnv], PythonSpace):
    """The platform's Iceberg REST catalog: Apache Polaris and its catalog setup."""

    image_registry: str = ""
    compose_project_name: str = ""

    def _polaris(self) -> PolarisCompose:
        project = current_project(
            env_code(self.env), Path(__file__).parent, self.compose_project_name
        )
        return PolarisCompose(project)

    @command()
    def up(self) -> None:
        """Start Polaris, wait until it is healthy, and set up its catalog, namespaces, principals and grants. Needs the object store and Postgres up."""
        polaris = self._polaris()
        write_env(PIN_FILE, self.image_registry)
        self.ctx.run(polaris.up_command(), env=polaris.env())
        # a dry run may find a running container, and must not write to it
        if self.ctx.dry_run:
            return
        with polaris_errors_exit():
            made = setup(polaris.url(), load_platform_config(), env_code(self.env))
        for line in made or ["nothing changed"]:
            console.echo(f"polaris: {line}", highlight=False)

    @command()
    def down(self) -> None:
        """Stop Polaris and leave other components running; its data is in Postgres."""
        polaris = self._polaris()
        # Compose needs the env file, and an `up` that failed early wrote none
        write_env(PIN_FILE, self.image_registry)
        self.ctx.run(polaris.down_command(), env=polaris.env())


class PolarisD(BasePolarisBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("d")


class PolarisN(BasePolarisBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("n")


class PolarisP(BasePolarisBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("p")


class PolarisLeaf(EnvBakebooks[BasePolarisBakebook]):
    d: BasePolarisBakebook = PolarisD()
    n: BasePolarisBakebook = PolarisN()
    p: BasePolarisBakebook = PolarisP()


bakebook = PolarisLeaf.get()
