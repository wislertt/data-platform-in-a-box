import os
from pathlib import Path

LEAF = Path(__file__).parents[2]
DAGS_FOLDER = Path(__file__).parent / "dags"
STEPS_VARIABLE = "BATCH_PAYMENTS_STEPS"


def failure_file(steps: Path) -> Path:
    """Where a failed step leaves its exit status: `airflow dags test` itself only says 1."""
    return steps.with_name("failed-step")


def airflow_home(project: str) -> Path:
    return LEAF / ".airflow" / project


def airflow_env(steps: Path, project: str) -> dict[str, str | None]:
    """Airflow with a home and a SQLite file of the Compose project, no examples, no telemetry and none of the caller's settings."""
    home = airflow_home(project)
    # None removes a variable: the caller's timezone alone would move the day
    callers: dict[str, str | None] = {
        k: None for k in os.environ if k.startswith("AIRFLOW_")
    }
    return callers | {
        "AIRFLOW_HOME": str(home),
        "AIRFLOW__CORE__DAGS_FOLDER": str(DAGS_FOLDER),
        "AIRFLOW__CORE__LOAD_EXAMPLES": "False",
        "AIRFLOW__DATABASE__SQL_ALCHEMY_CONN": f"sqlite:///{home / 'airflow.db'}",
        "AIRFLOW__DATABASE__LOAD_DEFAULT_CONNECTIONS": "False",
        "AIRFLOW__METRICS__STATSD_ON": "False",
        "AIRFLOW__METRICS__OTEL_ON": "False",
        "AIRFLOW__TRACES__OTEL_ON": "False",
        STEPS_VARIABLE: str(steps),
    }
