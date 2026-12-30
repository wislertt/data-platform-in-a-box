from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated

import typer
from bake import command, console
from bakelib import EnvBakebook, EnvBakebooks, GcpLandingZoneEnv, PythonSpace
from botocore.exceptions import ClientError
from platform_kit.compose import current_project, env_code, service_running
from platform_kit.images import write_env

from batch_ingest.hello import s3_client, write_hello
from batch_ingest.jars import JarError, fetch_jars, load_jars
from batch_ingest.spark import PIN_FILE, SparkCompose

LEAF = Path(__file__).parent
OLTP_TABLES = ("oltp_payments", "oltp_cards", "oltp_merchants")

LogicalDate = Annotated[str, typer.Option(help="Logical date, YYYY-MM-DD")]
LoadedAt = Annotated[
    str, typer.Option(help="The run's `_loaded_at`, ISO 8601 with a zone")
]


def _run_inputs(logical_date: str, loaded_at: str) -> tuple[date, datetime]:
    try:
        day = date.fromisoformat(logical_date)
        loaded = datetime.fromisoformat(loaded_at)
    except ValueError as error:
        console.error(str(error), markup=False)
        raise typer.Exit(1) from error
    if loaded.tzinfo is None:
        console.error(f"--loaded-at {loaded_at!r} has no zone", markup=False)
        raise typer.Exit(1)
    return day, loaded


class BaseBatchIngestBakebook(EnvBakebook[GcpLandingZoneEnv], PythonSpace):
    """The batch ingestion team's jobs."""

    image_registry: str = ""
    compose_project_name: str = ""
    # where the Spark job's jars are kept between runs
    spark_jars_dir: Path = LEAF / ".jars"

    @command()
    def write_hello(
        self,
        logical_date: LogicalDate,
        loaded_at: LoadedAt,
        raw_bucket: Annotated[str, typer.Option(help="The raw bucket's full name")],
        s3_endpoint: Annotated[str, typer.Option(help="The store's S3 endpoint URL")],
    ) -> None:
        """Land the hello row of one logical date in the raw bucket, unless that day already has one."""
        day, loaded = _run_inputs(logical_date, loaded_at)
        try:
            wrote = write_hello(s3_client(s3_endpoint), raw_bucket, day, loaded)
        except ClientError as error:
            console.error(str(error), markup=False)
            raise typer.Exit(1) from error
        verb = "wrote" if wrote else "kept the existing"
        console.echo(f"{verb} hello row for {day} in {raw_bucket}", highlight=False)

    @command()
    def land_oltp(self, logical_date: LogicalDate, loaded_at: LoadedAt) -> None:
        """Copy one logical date from Postgres to the raw.oltp_* tables with Spark, each table once. Needs the core up."""
        day, loaded = _run_inputs(logical_date, loaded_at)
        try:
            jars = fetch_jars(load_jars(PIN_FILE), self.spark_jars_dir)
        except JarError as error:
            console.error(str(error), markup=False)
            raise typer.Exit(1) from error
        project = current_project(env_code(self.env), LEAF, self.compose_project_name)
        # Compose would leave the project's network behind for a job that cannot reach anything
        if not service_running(project, "polaris"):
            console.error("Polaris is not running: run `bake up` first", markup=False)
            raise typer.Exit(1)
        write_env(PIN_FILE, self.image_registry)
        code = SparkCompose(project, self.spark_jars_dir).run(
            jars,
            "land.py",
            f"--logical-date={day.isoformat()}",
            f"--loaded-at={loaded.astimezone(UTC).isoformat()}",
            *OLTP_TABLES,
        )
        if code != 0:
            raise typer.Exit(1)


class BatchIngestD(BaseBatchIngestBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("d")


class BatchIngestN(BaseBatchIngestBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("n")


class BatchIngestP(BaseBatchIngestBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("p")


class BatchIngestLeaf(EnvBakebooks[BaseBatchIngestBakebook]):
    d: BaseBatchIngestBakebook = BatchIngestD()
    n: BaseBatchIngestBakebook = BatchIngestN()
    p: BaseBatchIngestBakebook = BatchIngestP()


bakebook = BatchIngestLeaf.get()
