"""One throwaway platform, driven only through root `bake`; needs Docker."""

import json
import shutil
import tempfile
import uuid
from collections.abc import Generator, Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.bakefile.locations import built_site_dir
from tests.acceptance.checks import content_hash
from tests.acceptance.constants import SEED, TABLE_KEYS
from tests.helpers import REPO, run_bake

ECB_FILE = REPO / "tests/fixtures/ecb/exr.csv"


@dataclass(frozen=True)
class Table:
    columns: list[str]
    rows: list[list[Any]]


@dataclass
class Stack:
    project: str
    folder: Path
    env: dict[str, str]
    command_limit: float | None = None

    @property
    def state_dir(self) -> Path:
        return Path(self.env["STATE_DIR"])

    def bake(self, *args: str) -> tuple[int, str]:
        return run_bake(*args, env=self.env, time_limit=self.command_limit)

    def run(self, *args: str) -> str:
        """`bake`, required to pass."""
        code, output = self.bake(*args)
        assert code == 0, f"bake {' '.join(args)} failed:\n{output}"
        return output

    def _query(self, engine: str, sqls: Iterable[str], *args: str) -> list[Table]:
        out = self.folder / "query.json"
        out.unlink(missing_ok=True)
        statements = [word for sql in sqls for word in ("--sql", sql)]
        self.run("query", engine, *statements, "--out", str(out), *args)
        return [Table(**result) for result in json.loads(out.read_text())]

    def trino(self, *sqls: str) -> list[Table]:
        # sa-dbt is the one principal that reads every namespace
        return self._query("trino", sqls, "--principal", "sa-dbt")

    def postgres(self, *sqls: str) -> list[Table]:
        return self._query("postgres", sqls)

    def lakehouse_hashes(self, schemas: tuple[str, ...]) -> dict[str, str]:
        """The content hash of every table in `schemas`, each table of the payments chain among them."""
        listed = ", ".join(f"'{schema}'" for schema in schemas)
        [found] = self.trino(
            "select table_schema, table_name from pay.information_schema.tables"
            f" where table_schema in ({listed})"
        )
        names = sorted(f"{schema}.{table}" for schema, table in found.rows)
        required = {n for n in TABLE_KEYS if n.split(".")[0] in schemas}
        assert required <= set(names), f"missing tables: {required - set(names)}"
        selects = [
            'select * from pay."{}"."{}"'.format(*name.split(".")) for name in names
        ]
        return _hashes(names, self.trino(*selects))

    def postgres_hashes(self, tables: tuple[str, ...]) -> dict[str, str]:
        selects = [f"select * from {table}" for table in tables]
        return _hashes(
            [f"postgres.{table}" for table in tables], self.postgres(*selects)
        )

    def page_html(self) -> str:
        return (built_site_dir(self.project) / "index.html").read_text()


def _hashes(names: list[str], tables: list[Table]) -> dict[str, str]:
    return {
        name: content_hash(table.columns, table.rows)
        for name, table in zip(names, tables, strict=True)
    }


@contextmanager
def throwaway_platform(command_limit: float | None = None) -> Generator[Stack]:
    """A `d` platform in a Compose project of its own with no volumes, removed afterwards."""
    project = f"dpbox-test-{uuid.uuid4().hex[:6]}"
    folder = Path(tempfile.mkdtemp(prefix="dpbox-test-"))
    stack = Stack(
        project,
        folder,
        env={
            "ENV": "d",
            "COMPOSE_PROJECT_NAME": project,
            "LOCAL_AWS_CONFIG": str(folder / "aws-config"),
            "ECB_SOURCE": str(ECB_FILE),
            "SIMULATOR_SEED": SEED,
            "STATE_BACKEND": "local",
            "STATE_DIR": str(folder / "state"),
        },
        command_limit=command_limit,
    )
    try:
        yield stack
    finally:
        stack.run("down", "--volumes")
        shutil.rmtree(built_site_dir(project), ignore_errors=True)
        shutil.rmtree(folder, ignore_errors=True)
