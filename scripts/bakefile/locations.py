from pathlib import Path

REPO = Path(__file__).parents[2]
DATA_PLATFORM = Path("data-platform")
OBJECT_STORE_LEAF = DATA_PLATFORM / "undercurrents/platform/object-store"
PLATFORM_KIT_LEAF = DATA_PLATFORM / "undercurrents/platform/platform-kit"
BATCH_INGEST_LEAF = DATA_PLATFORM / "producer/1-ingestion/batch-ingest"
SITE_LEAF = DATA_PLATFORM / "consumer/site"


def built_site_dir(project: str) -> Path:
    """Where `5-site` builds the page, one folder per Compose project so two worktrees never share one."""
    return REPO / SITE_LEAF / "build" / project
