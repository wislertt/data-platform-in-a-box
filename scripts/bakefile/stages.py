import json
import subprocess
import tempfile
from collections.abc import Callable, Generator, Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, date, datetime
from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Annotated
from urllib.parse import urlsplit

import typer
import yaml
from bake import Bakebook, command, console
from object_store import IN_NETWORK_S3_ENDPOINT, S3_SERVICE
from platform_kit.compose import Env, project_network
from platform_kit.images import compose_files
from platform_kit.naming import Bucket, bucket_name, load_platform_config

from scripts.bakefile.locations import (
    BATCH_INGEST_LEAF,
    DBT_LEAF,
    OBJECT_STORE_LEAF,
    ORCHESTRATION_LEAF,
    PAYMENTS_SERVICE_LEAF,
    POLARIS_LEAF,
    POSTGRES_LEAF,
    REPO,
    SITE_LEAF,
    TRINO_LEAF,
    built_site_dir,
)

# the core leaves in the order `bake up` starts them, each with the service that shows it is up
CORE_SERVICES = {
    OBJECT_STORE_LEAF: S3_SERVICE,
    POSTGRES_LEAF: "postgres",
    POLARIS_LEAF: "polaris",
}
IN_NETWORK_TRINO_URL = "http://trino:8080"
BATCH_PRINCIPAL = "sa-dbt"
# filled in by whoever runs a step: the run's date, and the URL of the Trino that is up by then
LOGICAL_DATE = "{logical_date}"
TRINO_URL = "{trino_url}"


class Stage(StrEnum):
    """A stage of `bake e2e`, named `<number>-<short name>`; members are in number order."""

    batch = "2-batch"
    site = "5-site"


class Orchestrator(StrEnum):
    """What runs the steps of `2-batch`."""

    bake = "bake"
    airflow = "airflow"


def stages_to_run(stage: Stage | None) -> list[Stage]:
    return [stage] if stage else list(Stage)


def _declares(leaf: Path, service: str) -> bool:
    """Whether a Compose file of `leaf` has `service`."""
    return any(
        service in ((yaml.safe_load(path.read_text()) or {}).get("services") or {})
        for path in compose_files(leaf)
    )


def running_services(project: str) -> set[str]:
    """Every service running in `project`, the core's or not."""
    result = subprocess.run(
        ["docker", "compose", "--project-name", project, "ps"]
        + ["--status", "running", "--services"],
        capture_output=True,
        text=True,
        check=True,
    )
    return set(result.stdout.split())


def core_leaves_down(running: set[str]) -> list[Path]:
    """The core leaves whose service is not `running`, in start order; a leaf with no service yet counts as up."""
    return [
        leaf
        for leaf, service in CORE_SERVICES.items()
        if service not in running and _declares(REPO / leaf, service)
    ]


def _stop_all(stops: Iterable[Callable[[], object]]) -> list[Exception]:
    """Run every stop, also after one fails; return the failures."""
    failures: list[Exception] = []
    for stop in stops:
        try:
            stop()
        except Exception as error:  # noqa: BLE001
            failures.append(error)
    return failures


@contextmanager
def stopped_afterwards(stops: Iterable[Callable[[], object]]) -> Generator[None]:
    """Run every stop at the end; an error raised inside wins over a failed stop."""
    try:
        yield
    except BaseException:
        for failure in _stop_all(stops):
            console.error("the run failed first, then a stop did", cause=failure)
        raise
    if failures := _stop_all(stops):
        raise failures[0]


def _from_any_folder(source: str) -> str:
    """A URL as it is, a file's path made absolute: the leaf's `bake` runs in another folder."""
    return source if "://" in source else str(Path(source).resolve())


def stage_leaf_commands(
    stage: Stage,
    day: date | str,
    loaded_at: datetime,
    *,
    env: Env,
    project: str,
    simulator_seed: int,
    ecb_source: str,
) -> Iterator[tuple[Path, *tuple[str, ...]]]:
    """Each leaf command of `stage`, in order: the leaf, then its arguments. `5-site` leaves out the Trino it runs on."""
    match stage:
        case Stage.batch:
            logical_date = ["--logical-date", str(day)]
            run_inputs = [*logical_date, "--loaded-at", loaded_at.isoformat()]
            seed = ["--seed", str(simulator_seed)]
            yield (PAYMENTS_SERVICE_LEAF, "simulate", *logical_date, *seed)
            yield (BATCH_INGEST_LEAF, "land-oltp", *run_inputs)
            source = ["--source", _from_any_folder(ecb_source)] if ecb_source else []
            yield (BATCH_INGEST_LEAF, "land-ecb", *run_inputs, *source)
            yield (TRINO_LEAF, "up", "--principal", BATCH_PRINCIPAL)
            yield (DBT_LEAF, "build-day", *run_inputs, "--trino-url", TRINO_URL)
            # before `down`, which also runs after a failed build
            yield (PAYMENTS_SERVICE_LEAF, "finish-day", *logical_date)
            yield (TRINO_LEAF, "down")
        case Stage.site:
            export_location = [
                "--exp-bucket",
                bucket_name(env, Bucket("exp", "site"), load_platform_config()),
                "--s3-endpoint",
                IN_NETWORK_S3_ENDPOINT,
                "--network",
                project_network(project),
            ]
            trino_url = ["--trino-url", IN_NETWORK_TRINO_URL]
            yield (SITE_LEAF, "export", *trino_url, *export_location)
            yield (
                SITE_LEAF,
                "build",
                *export_location,
                "--out",
                str(built_site_dir(project)),
            )


class ChainSettings(Bakebook):
    """The root's `bake e2e`, and the settings its stages' jobs take."""

    simulator_seed: int = 42
    # a CSV file of rates or another series URL; empty means the ECB data API
    ecb_source: str = ""

    if TYPE_CHECKING:

        def down(self, volumes: bool = False) -> None: ...
        def _env(self) -> Env: ...
        def _project(self) -> str: ...
        def _run_leaf(self, leaf: Path, *args: str) -> None: ...
        def _trino_reserved(
            self, project: str, principal: str
        ) -> AbstractContextManager[None]: ...
        def _trino_running(
            self, project: str, principal: str
        ) -> AbstractContextManager[None]: ...
        def _trino_up(
            self, project: str, principal: str
        ) -> AbstractContextManager[str]: ...
        def _trino_runs_as(self, project: str, principal: str) -> bool: ...
        def _sync_leaf(self, leaf: Path) -> None: ...

    @command()
    def e2e(
        self,
        logical_date: Annotated[
            str, typer.Option(help="The logical date to run, as YYYY-MM-DD")
        ],
        stage: Annotated[
            Stage | None,
            typer.Argument(help="Run only this stage (default: every stage)"),
        ] = None,
        orchestrator: Annotated[
            Orchestrator, typer.Option(help="What runs the steps of 2-batch")
        ] = Orchestrator.bake,
    ) -> None:
        """Run the stages for one logical date, starting the core first if it is down and stopping it again only then."""
        # the run's one wall clock read, passed into every job as `_loaded_at`
        loaded_at = datetime.now(UTC)
        try:
            day = date.fromisoformat(logical_date)
        except ValueError as error:
            console.error(f"--logical-date: {error}", markup=False)
            raise typer.Exit(1) from error
        project = self._project()
        by_airflow = orchestrator is Orchestrator.airflow
        if by_airflow:
            if Stage.batch not in stages_to_run(stage):
                console.error(
                    f"--orchestrator airflow runs only {Stage.batch.value}, not {Stage.site.value}",
                    markup=False,
                )
                raise typer.Exit(1)
            self._refuse_a_login_in_the_source()
        with self._core_up(project):
            for current in stages_to_run(stage):
                console.echo(f"stage {current.value}", highlight=False)
                commands = stage_leaf_commands(
                    current,
                    LOGICAL_DATE if by_airflow and current is Stage.batch else day,
                    loaded_at,
                    env=self._env(),
                    project=project,
                    simulator_seed=self.simulator_seed,
                    ecb_source=self.ecb_source,
                )
                match current:
                    case Stage.batch if by_airflow:
                        self._batch_by_airflow(project, day, list(commands))
                    case Stage.batch:
                        # `_trino_up` is the list's `up` and `down`, and skips both for a running Trino
                        *jobs, _, build, finish, _ = commands
                        with self._trino_reserved(project, BATCH_PRINCIPAL):
                            for leaf, *args in jobs:
                                self._run_leaf(leaf, *args)
                            # Spark has exited: the two together would not fit in memory
                            with self._trino_up(project, BATCH_PRINCIPAL) as url:
                                leaf, *args = build
                                self._run_leaf(
                                    leaf, *(url if a == TRINO_URL else a for a in args)
                                )
                                self._run_leaf(*finish)
                    case Stage.site:
                        export, build = commands
                        with (
                            self._trino_reserved(project, "sa-trino"),
                            self._trino_running(project, "sa-trino"),
                        ):
                            self._run_leaf(*export)
                        self._run_leaf(*build)

    def _refuse_a_login_in_the_source(self) -> None:
        """Airflow logs and stores each step's arguments, so refuse a URL that could carry a login."""
        if "://" not in self.ecb_source:
            return
        url = urlsplit(self.ecb_source)
        if url.username or url.password or url.query:
            console.error(
                "ECB_SOURCE has a login or a query, which Airflow would log:"
                " use --orchestrator bake",
                markup=False,
            )
            raise typer.Exit(1)

    def _batch_by_airflow(
        self, project: str, day: date, commands: list[tuple[Path, *tuple[str, ...]]]
    ) -> None:
        """Hand the steps of `2-batch` to the DAG as JSON, and stop the Trino this run starts however Airflow ends."""
        with self._trino_reserved(project, BATCH_PRINCIPAL):
            stops: list[Callable[[], object]] = [
                partial(self._run_leaf, TRINO_LEAF, "down")
            ]
            if self._trino_runs_as(project, BATCH_PRINCIPAL):
                commands = [c for c in commands if c[0] != TRINO_LEAF]
                stops = []
            # the DAG calls the leaves itself, so their environments must exist
            for leaf in {TRINO_LEAF, *(leaf for leaf, *_ in commands)}:
                self._sync_leaf(leaf)
            handed = {
                "trino": str(REPO / TRINO_LEAF),
                "steps": [
                    {"leaf": str(REPO / leaf), "args": args} for leaf, *args in commands
                ],
            }
            with tempfile.TemporaryDirectory(prefix="dpbox-steps-") as folder:
                steps = Path(folder) / "steps.json"
                steps.write_text(json.dumps(handed))
                with stopped_afterwards(stops):
                    self._run_leaf(
                        ORCHESTRATION_LEAF,
                        "dags-test",
                        *("--logical-date", day.isoformat()),
                        *("--steps", str(steps)),
                        *("--project", project),
                    )

    @contextmanager
    def _core_up(self, project: str) -> Generator[None]:
        """Start the core if a part of it is down, and afterwards stop only what was down."""
        running = running_services(project)
        leaves = core_leaves_down(running)
        if not leaves:
            yield
            return
        stops: list[Callable[[], object]] = (
            [partial(self._run_leaf, leaf, "down") for leaf in reversed(leaves)]
            if running
            else [partial(self.down, volumes=False)]
        )
        with stopped_afterwards(stops):
            self.ctx.run(["bake", "up"])
            yield
