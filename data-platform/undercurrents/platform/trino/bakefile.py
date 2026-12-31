import json
from pathlib import Path
from typing import Annotated

import typer
from bake import command, console
from bakelib import EnvBakebook, EnvBakebooks, GcpLandingZoneEnv, PythonSpace
from platform_kit.compose import current_project, env_code
from platform_kit.images import write_env
from platform_kit.naming import load_platform_config

from trino_engine import PIN_FILE, TrinoCompose, TrinoError, run_query


def fail(message: str) -> typer.Exit:
    """Print `message`, with no traceback; raise what this returns to exit 1."""
    console.error(message, markup=False)
    return typer.Exit(1)


class BaseTrinoBakebook(EnvBakebook[GcpLandingZoneEnv], PythonSpace):
    """The platform's SQL engine: Trino over the Iceberg catalog."""

    image_registry: str = ""
    compose_project_name: str = ""

    def _trino(self) -> TrinoCompose:
        return TrinoCompose(
            current_project(
                env_code(self.env), Path(__file__).parent, self.compose_project_name
            )
        )

    def _running_trino(self) -> TrinoCompose:
        trino = self._trino()
        if not trino.running():
            raise fail("trino is not running: run `bake up --principal <name>` first")
        return trino

    @command()
    def up(
        self,
        principal: Annotated[
            str, typer.Option(help="The Polaris principal Trino reads and writes as")
        ],
    ) -> None:
        """Start Trino as --principal and wait until it is healthy; restart one that runs as another. Needs the object store, Postgres and Polaris up."""
        known = [x.name for x in load_platform_config().polaris_principals]
        if principal not in known:
            raise fail(f"--principal takes one of {', '.join(known)}")
        trino = self._trino()
        write_env(PIN_FILE, self.image_registry)
        self.ctx.run(trino.up_command(), env=trino.env(principal))

    @command()
    def down(self) -> None:
        """Stop Trino and leave other components running."""
        trino = self._trino()
        # Compose needs the env file, and an `up` that failed early wrote none
        write_env(PIN_FILE, self.image_registry)
        self.ctx.run(trino.down_command(), env=trino.env())

    @command()
    def address(self) -> None:
        """Print the URL on this computer that reaches Trino."""
        console.echo(self._running_trino().address(), highlight=False)

    @command()
    def query(
        self,
        sql: Annotated[
            list[str], typer.Option(help="One statement; repeat to run more, in order")
        ],
        out: Annotated[
            Path, typer.Option(help="Where the JSON results go", dir_okay=False)
        ],
    ) -> None:
        """Run each --sql on the running Trino, in catalog `pay`, and write the results to --out as JSON."""
        if not out.parent.is_dir():
            raise fail(f"the folder of --out does not exist: {out.parent}")
        url = self._running_trino().address()
        try:
            results = [run_query(url, statement) for statement in sql]
        except TrinoError as error:
            raise fail(str(error)) from error
        out.write_text(json.dumps(results))


class TrinoD(BaseTrinoBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("d")


class TrinoN(BaseTrinoBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("n")


class TrinoP(BaseTrinoBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("p")


class TrinoLeaf(EnvBakebooks[BaseTrinoBakebook]):
    d: BaseTrinoBakebook = TrinoD()
    n: BaseTrinoBakebook = TrinoN()
    p: BaseTrinoBakebook = TrinoP()


bakebook = TrinoLeaf.get()
