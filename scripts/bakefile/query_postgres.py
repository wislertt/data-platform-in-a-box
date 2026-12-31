from collections.abc import Callable, Sequence
from pathlib import Path

from scripts.bakefile.locations import POSTGRES_LEAF


def query_postgres(
    run_leaf: Callable[..., None], sqls: Sequence[str], out: Path
) -> None:
    """The Postgres half of `bake query`; `run_leaf(leaf, *args)` runs a leaf's `bake`."""
    statements = [word for sql in sqls for word in ("--sql", sql)]
    # the leaf's `bake` runs in another folder, so the path goes absolute
    run_leaf(POSTGRES_LEAF, "query", *statements, "--out", str(out.resolve()))
