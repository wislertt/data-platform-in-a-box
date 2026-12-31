import subprocess
from collections.abc import Callable, Generator, Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, date, datetime
from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer
import yaml
from bake import Bakebook, command, console
from object_store import IN_NETWORK_S3_ENDPOINT, S3_SERVICE, StoreCompose, get_store
from platform_kit.compose import Env, project_network
from platform_kit.images import compose_files
from platform_kit.naming import Bucket, bucket_name, load_platform_config

from scripts.bakefile.locations import (
    BATCH_INGEST_LEAF,
    DBT_LEAF,
    OBJECT_STORE_LEAF,
    PAYMENTS_SERVICE_LEAF,
    POLARIS_LEAF,
    POSTGRES_LEAF,
    REPO,
    SITE_LEAF,
    built_site_dir,
)

# the core leaves in the order `bake up` starts them, each with the service that shows it is up
CORE_SERVICES = {
    OBJECT_STORE_LEAF: S3_SERVICE,
    POSTGRES_LEAF: "postgres",
    POLARIS_LEAF: "polaris",
}


class Stage(StrEnum):
    """A stage of `bake e2e`, named `<number>-<short name>`; members are in number order."""

    batch = "2-batch"
    site = "5-site"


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
    day: date,
    loaded_at: datetime,
    *,
    env: Env,
    project: str,
    object_store: str,
    simulator_seed: int,
    ecb_source: str,
) -> Iterator[tuple[Path, *tuple[str, ...]]]:
    """Each leaf command `stage` runs without Trino, in order: the leaf, then its arguments."""
    config = load_platform_config()
    raw_bucket = bucket_name(env, Bucket("raw"), config)
    match stage:
        case Stage.batch:
            compose = StoreCompose(project, get_store(object_store))
            logical_date = ["--logical-date", day.isoformat()]
            run_inputs = [*logical_date, "--loaded-at", loaded_at.isoformat()]
            yield (
                BATCH_INGEST_LEAF,
                "write-hello",
                *run_inputs,
                "--raw-bucket",
                raw_bucket,
                "--s3-endpoint",
                f"http://{compose.s3_address()}",
            )
            seed = ["--seed", str(simulator_seed)]
            yield (PAYMENTS_SERVICE_LEAF, "simulate", *logical_date, *seed)
            yield (BATCH_INGEST_LEAF, "land-oltp", *run_inputs)
            source = ["--source", _from_any_folder(ecb_source)] if ecb_source else []
            yield (BATCH_INGEST_LEAF, "land-ecb", *run_inputs, *source)
        case Stage.site:
            export_location = [
                "--exp-bucket",
                bucket_name(env, Bucket("exp", "site"), config),
                "--s3-endpoint",
                IN_NETWORK_S3_ENDPOINT,
                "--network",
                project_network(project),
            ]
            yield (SITE_LEAF, "export", "--raw-bucket", raw_bucket, *export_location)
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
    # a file of rates; empty means the ECB data API
    ecb_source: str = ""

    if TYPE_CHECKING:
        object_store: str

        def down(self, volumes: bool = False) -> None: ...
        def _env(self) -> Env: ...
        def _project(self) -> str: ...
        def _run_leaf(self, leaf: Path, *args: str) -> None: ...
        def _trino_reserved(
            self, project: str, principal: str
        ) -> AbstractContextManager[None]: ...
        def _trino_up(
            self, project: str, principal: str
        ) -> AbstractContextManager[str]: ...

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
        with self._core_up(project):
            for current in stages_to_run(stage):
                console.echo(f"stage {current.value}", highlight=False)
                run_jobs = partial(self._run_jobs, current, day, loaded_at, project)
                match current:
                    case Stage.batch:
                        with self._trino_reserved(project, "sa-dbt"):
                            run_jobs()
                            # Spark has exited: the two together would not fit in memory
                            with self._trino_up(project, "sa-dbt") as url:
                                self._build_day(day, loaded_at, url)
                    case Stage.site:
                        run_jobs()

    def _run_jobs(
        self, stage: Stage, day: date, loaded_at: datetime, project: str
    ) -> None:
        for leaf, *args in stage_leaf_commands(
            stage,
            day,
            loaded_at,
            env=self._env(),
            project=project,
            object_store=self.object_store,
            simulator_seed=self.simulator_seed,
            ecb_source=self.ecb_source,
        ):
            self._run_leaf(leaf, *args)

    def _build_day(self, day: date, loaded_at: datetime, trino_url: str) -> None:
        run_inputs = [
            *("--logical-date", day.isoformat()),
            *("--loaded-at", loaded_at.isoformat()),
        ]
        self._run_leaf(DBT_LEAF, "build-day", *run_inputs, "--trino-url", trino_url)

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
