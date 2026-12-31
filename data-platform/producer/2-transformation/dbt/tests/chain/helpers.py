import csv
import hashlib
import json
import os
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CHAIN = Path(__file__).parent
LEAF = CHAIN.parents[1]
REPO = LEAF.parents[3]
TRINO_LEAF = REPO / "data-platform/undercurrents/platform/trino"
TOY_PROJECT = CHAIN / "toy_project"
FIXTURES = LEAF / "tests" / "fixtures" / "raw"

STAMP = "timestamp(6) with time zone"
METADATA = {"_logical_date": "date", "_loaded_at": STAMP, "_source": "varchar"}


def new_project() -> str:
    """A Compose project of a test's own, so it never touches the developer's containers."""
    return f"dpbox-test-{uuid.uuid4().hex[:6]}"


@dataclass(frozen=True)
class Chain:
    """The real core and Trino of one Compose project; `folder` takes what the runs write."""

    project: str
    folder: Path

    def bake(self, *args: str, cwd: Path) -> str:
        """Run `bake` as a developer would, outside this leaf's venv."""
        dropped = {"VIRTUAL_ENV", "COMPOSE_PROJECT_NAME"}
        env = {k: v for k, v in os.environ.items() if k not in dropped}
        if not (cwd / ".venv").exists():
            # without it bake runs a leaf in the root's .venv, which lacks the leaf's package
            sync = ["uv", "sync", "--frozen", "--all-groups", "--all-extras"]
            subprocess.run(sync, cwd=cwd, env=env, check=True)
        result = subprocess.run(
            ["bake", *args],
            cwd=cwd,
            env=env
            | {
                "COMPOSE_PROJECT_NAME": self.project,
                # keeps test runs from rewriting the developer's own .aws/config
                "LOCAL_AWS_CONFIG": str(self.folder / "aws" / "config"),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        printed = result.stdout + result.stderr
        assert result.returncode == 0, printed
        return printed

    def core_up(self) -> None:
        self.bake("up", cwd=REPO)

    def trino_up(self, principal: str) -> None:
        """Start Trino as `principal`, or restart one that runs as another."""
        self.bake("up", "--principal", principal, cwd=TRINO_LEAF)

    def down(self, *args: str) -> None:
        """Stop every container of the project, Trino included."""
        self.bake("down", *args, cwd=REPO)

    def query(self, *sqls: str) -> list[list[list[Any]]]:
        """The rows of each statement, from the Trino leaf's `query`."""
        out = self.folder / "query.json"
        statements = [word for sql in sqls for word in ("--sql", sql)]
        self.bake("query", *statements, "--out", str(out), cwd=TRINO_LEAF)
        return [result["rows"] for result in json.loads(out.read_text())]

    def content_hash(self, table: str) -> str:
        """The spec's content hash: every column except `_loaded_at`."""
        [columns] = self.query(f"show columns from {table}")
        kept = ", ".join(name for name, *_ in columns if name != "_loaded_at")
        [rows] = self.query(f"select {kept} from {table}")
        lines = sorted(json.dumps(row) for row in rows)
        return hashlib.sha256("\n".join(lines).encode()).hexdigest()

    def dbt_build(
        self, project: Path, day: str, *args: str, hour: int = 23
    ) -> subprocess.CompletedProcess[str]:
        """`dbt build` of `project` for one logical date; `hour` is when the run loaded."""
        port = self.bake("address", cwd=TRINO_LEAF).strip().rsplit(":", 1)[-1]
        variables = {"logical_date": day, "loaded_at": f"{day} {hour}:00:00+00:00"}
        return subprocess.run(
            [
                *("uv", "run", "--project", str(LEAF), "dbt", "build"),
                *("--project-dir", str(project), "--profiles-dir", str(LEAF)),
                *("--target", "trino", "--vars", json.dumps(variables)),
                *("--target-path", str(self.folder / "target" / project.name)),
                *("--log-path", str(self.folder / "logs" / project.name)),
                *args,
            ],
            env=os.environ | {"DBT_TRINO_HOST": "127.0.0.1", "DBT_TRINO_PORT": port},
            capture_output=True,
            text=True,
            check=False,
        )

    def dbt_build_ok(self, project: Path, day: str, *args: str, hour: int = 23) -> None:
        result = self.dbt_build(project, day, *args, hour=hour)
        assert result.returncode == 0, result.stdout + result.stderr


def table_sql(
    table: str, columns: dict[str, str], rows: list[dict[str, str]]
) -> list[str]:
    """The statements that create `table` and fill it from text values."""
    types = columns | METADATA
    values = ", ".join(
        "(" + ", ".join(f"cast('{row[c]}' as {t})" for c, t in types.items()) + ")"
        for row in rows
    )
    declared = ", ".join(f"{column} {kind}" for column, kind in types.items())
    return [
        f"create table {table} ({declared})",
        f"insert into {table} values {values}",
    ]


def toy_cards_sql() -> list[str]:
    """A full copy of two cards on each of three days: card 1 changes on days 2 and 3."""
    copies = [
        ("2026-01-01", "card_000001", "active", "2025-12-31"),
        ("2026-01-01", "card_000002", "active", "2025-12-31"),
        ("2026-01-02", "card_000001", "blocked", "2026-01-02"),
        ("2026-01-02", "card_000002", "active", "2025-12-31"),
        ("2026-01-03", "card_000001", "active", "2026-01-03"),
        ("2026-01-03", "card_000002", "active", "2025-12-31"),
    ]
    rows = [
        {
            "card_id": card,
            "status": status,
            "updated_at": f"{changed} 08:30:00.123456 UTC",
            "_logical_date": day,
            "_loaded_at": f"{day} 22:00:00 UTC",
            "_source": "postgres.payments.card",
        }
        for day, card, status, changed in copies
    ]
    columns = {"card_id": "varchar", "status": "varchar", "updated_at": STAMP}
    return table_sql("raw.toy_card", columns, rows)


def fixture_sql(table: str) -> list[str]:
    """The statements that land the leaf's fixture of `raw.<table>`, which holds text and timestamps only."""
    with (FIXTURES / f"{table}.csv").open() as file:
        rows = list(csv.DictReader(file))
    columns = {
        name: STAMP if name in ("created_at", "updated_at") else "varchar"
        for name in rows[0]
        if name not in METADATA
    }
    return table_sql(f"raw.{table}", columns, rows)
