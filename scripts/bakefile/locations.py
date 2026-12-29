from pathlib import Path

REPO = Path(__file__).parents[2]
OBJECT_STORE_LEAF = Path("undercurrents/platform/object-store")
BATCH_INGEST_LEAF = Path("producer/1-ingestion/batch-ingest")
SITE_LEAF = Path("consumer/site")


def built_site_dir(project: str) -> Path:
    """Where `5-site` builds the page, one folder per Compose project so two worktrees never share one."""
    return REPO / SITE_LEAF / "build" / project
