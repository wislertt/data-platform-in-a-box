from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from datetime import date, datetime
from enum import StrEnum
from pathlib import Path

from object_store import IN_NETWORK_S3_ENDPOINT, StoreCompose, get_store
from platform_kit.compose import Env, project_network
from platform_kit.naming import Bucket, bucket_name, load_platform_config

from scripts.bakefile.locations import BATCH_INGEST_LEAF, SITE_LEAF, built_site_dir


class Stage(StrEnum):
    """A stage of `bake e2e`, named `<number>-<short name>`; members are in number order."""

    batch = "2-batch"
    site = "5-site"


def stages_to_run(stage: Stage | None) -> list[Stage]:
    return [stage] if stage else list(Stage)


@contextmanager
def core_started_if_down(
    running: bool, up: Callable[[], object], down: Callable[[], object]
) -> Generator[None]:
    """Start the core when it is not `running`, and stop it afterwards only then."""
    if running:
        yield
        return
    up()
    try:
        yield
    finally:
        down()


def stage_leaf_commands(
    stage: Stage,
    day: date,
    loaded_at: datetime,
    *,
    env: Env,
    project: str,
    object_store: str,
) -> Iterator[tuple[Path, *tuple[str, ...]]]:
    """Each leaf command `stage` runs, in order: the leaf, then its arguments."""
    config = load_platform_config()
    raw_bucket = bucket_name(env, Bucket("raw"), config)
    match stage:
        case Stage.batch:
            compose = StoreCompose(project, get_store(object_store))
            yield (
                BATCH_INGEST_LEAF,
                "write-hello",
                "--logical-date",
                day.isoformat(),
                "--loaded-at",
                loaded_at.isoformat(),
                "--raw-bucket",
                raw_bucket,
                "--s3-endpoint",
                f"http://{compose.s3_address()}",
            )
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
