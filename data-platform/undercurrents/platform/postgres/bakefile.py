import json
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

import typer
from bake import command, console
from bakelib import EnvBakebook, EnvBakebooks, GcpLandingZoneEnv, PythonSpace
from platform_kit.compose import current_project, env_code
from platform_kit.images import write_env
from platform_kit.naming import load_platform_config

from postgres import PIN_FILE, PostgresCompose, PsqlError, provision, run_query


@contextmanager
def psql_errors_exit() -> Generator[None]:
    """Print what psql said, with no traceback, and exit 1."""
    try:
        yield
    except PsqlError as error:
        console.error(str(error), markup=False)
        raise typer.Exit(1) from error


class BasePostgresBakebook(EnvBakebook[GcpLandingZoneEnv], PythonSpace):
    """The platform's Postgres: the databases Polaris and the payments service use."""

    image_registry: str = ""
    compose_project_name: str = ""

    def _postgres(self) -> PostgresCompose:
        return PostgresCompose(
            current_project(
                env_code(self.env), Path(__file__).parent, self.compose_project_name
            )
        )

    @command()
    def up(self) -> None:
        """Start Postgres, wait until it is healthy, and create its missing roles, databases and grants."""
        postgres = self._postgres()
        write_env(PIN_FILE, self.image_registry)
        self.ctx.run(postgres.up_command(), env=postgres.env())
        # a dry run may find a running container, and must not write to it
        if self.ctx.dry_run:
            return
        with psql_errors_exit():
            made = provision(postgres, load_platform_config().postgres_principals)
        for line in made or ["nothing changed"]:
            console.echo(f"postgres: {line}", highlight=False)

    @command()
    def down(self, volumes: bool = False) -> None:
        """Stop Postgres and leave other components running; with --volumes also delete its data."""
        postgres = self._postgres()
        # Compose needs the env file, and an `up` that failed early wrote none
        write_env(PIN_FILE, self.image_registry)
        self.ctx.run(postgres.down_command(volumes), env=postgres.env())

    @command()
    def address(self) -> None:
        """Print the `host:port` on this computer that reaches Postgres."""
        console.echo(self._postgres().address(), highlight=False)

    @command()
    def query(
        self,
        sql: Annotated[
            list[str],
            typer.Option(
                help="One statement, a `;` only at its end; repeat to run more, in order"
            ),
        ],
        out: Annotated[
            Path, typer.Option(help="Where the JSON results go", dir_okay=False)
        ],
    ) -> None:
        """Run each --sql on database `payments` as `sa_payments` and write the results to --out as JSON."""
        if not out.parent.is_dir():
            console.error(
                f"the folder of --out does not exist: {out.parent}", markup=False
            )
            raise typer.Exit(1)
        postgres = self._postgres()
        with psql_errors_exit():
            results = [run_query(postgres, statement) for statement in sql]
        out.write_text(json.dumps(results))


class PostgresD(BasePostgresBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("d")


class PostgresN(BasePostgresBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("n")


class PostgresP(BasePostgresBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("p")


class PostgresLeaf(EnvBakebooks[BasePostgresBakebook]):
    d: BasePostgresBakebook = PostgresD()
    n: BasePostgresBakebook = PostgresN()
    p: BasePostgresBakebook = PostgresP()


bakebook = PostgresLeaf.get()
