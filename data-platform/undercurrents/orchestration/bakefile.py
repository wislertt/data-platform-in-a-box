from datetime import date
from pathlib import Path
from typing import Annotated

import typer
from bake import command, console
from bakelib import PythonSpace

from orchestration import airflow_env, airflow_home, failure_file


class OrchestrationBakebook(PythonSpace):
    """Airflow runs the steps of 2-batch for one logical date."""

    @command()
    def dags_test(
        self,
        logical_date: Annotated[str, typer.Option(help="Logical date, YYYY-MM-DD")],
        steps: Annotated[Path, typer.Option(help="The steps to run, as JSON")],
        project: Annotated[str, typer.Option(help="The Compose project of the run")],
    ) -> None:
        """Run the DAG `batch_payments` for one logical date."""
        try:
            day = date.fromisoformat(logical_date)
        except ValueError as error:
            console.error(f"--logical-date: {error}", markup=False)
            raise typer.Exit(1) from error
        env = airflow_env(steps.resolve(), project)
        failed = failure_file(steps)
        failed.unlink(missing_ok=True)
        airflow_home(project).mkdir(parents=True, exist_ok=True)
        self._python_run(["uv", "run", "airflow", "db", "migrate"], env=env)
        done = self._python_run(
            # with its offset, no configured timezone can move it
            [
                "uv",
                "run",
                "airflow",
                "dags",
                "test",
                "batch_payments",
                f"{day}T00:00:00+00:00",
            ],
            env=env,
            check=False,
        )
        # a failed teardown does not fail the DagRun
        if done.returncode or failed.exists():
            raise typer.Exit(
                int(failed.read_text()) if failed.exists() else done.returncode
            )


bakebook = OrchestrationBakebook()
