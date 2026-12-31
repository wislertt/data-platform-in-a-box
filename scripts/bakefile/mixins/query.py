import fcntl
import subprocess
import tempfile
from collections.abc import Callable, Generator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer
from bake import Bakebook, command, console

from scripts.bakefile.locations import TRINO_LEAF
from scripts.bakefile.query_postgres import query_postgres
from scripts.bakefile.stages import (
    core_leaves_down,
    running_services,
    stopped_afterwards,
)

TRINO_SERVICE = "trino"
# the leaf's compose.yaml sets it to the principal the container runs as
PRINCIPAL_LABEL = "dpbox.trino.principal"

Sql = Annotated[
    list[str], typer.Option(help="One statement; repeat to run more, in order")
]
Out = Annotated[Path, typer.Option(help="Where the JSON results go")]


@contextmanager
def only_one_trino_query(project: str) -> Generator[None]:
    """One `bake query trino` or batch stage of `project` at a time, so none stops the Trino another uses; the system unlocks when the process dies."""
    with (Path(tempfile.gettempdir()) / f"{project}-query-trino.lock").open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            console.echo(
                "waiting for another `bake query trino` or `bake e2e` to finish"
            )
            fcntl.flock(f, fcntl.LOCK_EX)
        yield


def running_principal(project: str) -> str:
    """The principal the running Trino of `project` was started as."""
    result = subprocess.run(
        ["docker", "ps"]
        + ["--filter", f"label=com.docker.compose.project={project}"]
        + ["--filter", f"label=com.docker.compose.service={TRINO_SERVICE}"]
        + ["--format", f'{{{{.Label "{PRINCIPAL_LABEL}"}}}}'],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


class QueryMixin(Bakebook):
    """The `bake query` commands of the root."""

    if TYPE_CHECKING:

        def _project(self) -> str: ...
        def _run_leaf(self, leaf: Path, *args: str) -> None: ...

    @command(group_name="query", name="trino")
    def query_trino(
        self,
        sql: Sql,
        out: Out,
        principal: Annotated[
            str, typer.Option(help="The Polaris principal Trino reads and writes as")
        ] = "sa-dbt",
    ) -> None:
        """Run each --sql on Trino and write the results to --out as JSON. Start Trino if it is down, and then stop it afterwards; one already running is used as it is, and refused when it runs as another principal. Needs the core up."""
        # the leaf's `bake` runs in another folder, so the path goes absolute
        out = out.resolve()
        if not out.parent.is_dir():
            console.error(
                f"the folder of --out does not exist: {out.parent}", markup=False
            )
            raise typer.Exit(1)
        project = self._project()
        statements = [word for statement in sql for word in ("--sql", statement)]
        with only_one_trino_query(project):
            running = running_services(project)
            if core_leaves_down(running):
                console.error("the core is not up: run `bake up` first", markup=False)
                raise typer.Exit(1)
            started = TRINO_SERVICE not in running
            if not started and (other := running_principal(project)) != principal:
                console.error(
                    f"trino is running as {other}, not {principal}: pass `--principal {other}`,"
                    f" or stop it with `bake -C {TRINO_LEAF} down`",
                    markup=False,
                )
                raise typer.Exit(1)
            stops: list[Callable[[], object]] = (
                [partial(self._run_leaf, TRINO_LEAF, "down")] if started else []
            )
            with stopped_afterwards(stops):
                if started:
                    self._run_leaf(TRINO_LEAF, "up", "--principal", principal)
                self._run_leaf(TRINO_LEAF, "query", *statements, "--out", str(out))

    @command(group_name="query", name="postgres")
    def query_postgres(self, sql: Sql, out: Out) -> None:
        """Run each --sql on database `payments` as `sa_payments` and write the results to --out as JSON. Needs the core up."""
        query_postgres(self._run_leaf, sql, out)
