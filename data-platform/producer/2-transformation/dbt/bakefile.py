import json
import os
from datetime import date, datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

import typer
from bake import command, console
from bakelib import PythonSpace

LEAF = Path(__file__).parent


class DbtBakebook(PythonSpace):
    """The dbt project that turns raw tables into staging, dimension, fact and mart tables."""

    @command()
    def build_day(
        self,
        logical_date: Annotated[str, typer.Option(help="Logical date, YYYY-MM-DD")],
        loaded_at: Annotated[
            str, typer.Option(help="The run's `_loaded_at`, ISO 8601 with a zone")
        ],
        trino_url: Annotated[
            str, typer.Option(help="Trino's URL; without it the build runs on DuckDB")
        ] = "",
    ) -> None:
        """Run `dbt build` for one logical date."""
        day = date.fromisoformat(logical_date)
        loaded = datetime.fromisoformat(loaded_at)
        if loaded.tzinfo is None:
            console.error(f"--loaded-at {loaded_at!r} has no zone", markup=False)
            raise typer.Exit(1)
        variables = {
            "logical_date": day.isoformat(),
            # a space before the offset would read as a zone name to DuckDB
            "loaded_at": loaded.isoformat(sep=" ", timespec="microseconds"),
        }
        if trino_url:
            url = urlsplit(trino_url)
            if not url.hostname or not url.port:
                console.error(
                    f"--trino-url {trino_url!r} needs a host and a port", markup=False
                )
                raise typer.Exit(1)
            env = {"DBT_TRINO_HOST": url.hostname, "DBT_TRINO_PORT": str(url.port)}
        else:
            env = {
                "DBT_DUCKDB_PATH": os.environ.get(
                    "DBT_DUCKDB_PATH", str(LEAF / "pay.duckdb")
                )
            }
        self._python_run(
            [
                *("uv", "run", "dbt", "build"),
                *("--project-dir", str(LEAF), "--profiles-dir", str(LEAF)),
                *("--target", "trino" if trino_url else "fixture"),
                *("--vars", json.dumps(variables)),
            ],
            env=env,
        )


bakebook = DbtBakebook()
