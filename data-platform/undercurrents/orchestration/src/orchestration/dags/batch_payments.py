"""The DAG `batch_payments`: one task per step of `2-batch`, each the leaf command `bake e2e` runs."""

import json
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

from airflow.providers.standard.operators.python import PythonOperator
from airflow.sdk import DAG, CronTriggerTimetable, get_current_context

from orchestration import STEPS_VARIABLE, failure_file

STEPS_FILE = Path(os.environ[STEPS_VARIABLE])
HANDED = json.loads(STEPS_FILE.read_text())


def leaf_env(leaf: str) -> dict[str, str]:
    """The environment the leaf's own tools run in, without Airflow's."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k != "VIRTUAL_ENV" and not k.startswith("AIRFLOW_")
    }
    airflow_bin = str(Path(sys.prefix) / "bin")
    path = [p for p in env["PATH"].split(os.pathsep) if p != airflow_bin]
    env["PATH"] = os.pathsep.join([str(Path(leaf) / ".venv/bin"), *path])
    return env


def bake(leaf: str, *args: str, capture: bool = False) -> str:
    """Run a leaf command, keeping the exit status of the first one that fails."""
    done = subprocess.run(
        ["bake", "-C", leaf, *args],
        env=leaf_env(leaf),
        stdout=subprocess.PIPE if capture else None,
        text=True,
        check=False,
    )
    if done.returncode:
        if not failure_file(STEPS_FILE).exists():
            failure_file(STEPS_FILE).write_text(str(done.returncode))
        raise RuntimeError(f"`bake {args[0]}` in {leaf} failed: {done.returncode}")
    return done.stdout or ""


def run_step(leaf: str, args: list[str]) -> None:
    # the data's day in `dags test` and in a scheduled run; a bare trigger stores none
    logical_date = get_current_context().get("logical_date")
    if logical_date is None:
        raise RuntimeError(
            "this run has no logical_date: pass one with"
            " `airflow dags trigger batch_payments --logical-date YYYY-MM-DD`"
        )
    values = {"{logical_date}": logical_date.date().isoformat()}
    if "{trino_url}" in args:
        url = bake(HANDED["trino"], "address", capture=True).strip()
        if not url:
            raise RuntimeError("Trino gave no address")
        values["{trino_url}"] = url
    bake(leaf, *(values.get(a, a) for a in args))


with DAG(
    "batch_payments",
    schedule=CronTriggerTimetable(
        "0 0 * * *", timezone="UTC", interval=timedelta(days=1)
    ),
    catchup=False,
) as dag:
    tasks = {}
    previous = None
    for step in HANDED["steps"]:
        name = f"{Path(step['leaf']).name}-{step['args'][0]}"
        tasks[name] = PythonOperator(
            task_id=name,
            python_callable=run_step,
            op_args=[step["leaf"], step["args"]],
        )
        if previous:
            previous >> tasks[name]
        previous = tasks[name]
    # Trino stops when a later step fails; `on_failure_fail_dagrun` would hide that failure
    if "trino-down" in tasks:
        tasks["trino-down"].as_teardown(setups=tasks["trino-up"].as_setup())
