# orchestration

Airflow runs the steps of `2-batch` for one logical date, one task per step, each the leaf command `bake e2e` runs:

```sh
bake e2e 2-batch --logical-date 2026-01-01 --orchestrator airflow
```

The date passed in is the day of data. Nothing schedules the DAG yet. A bare `airflow dags trigger` stores no `logical_date`, so its first step fails: pass the day of data with `--logical-date`.

The list of steps comes from `scripts/bakefile/stages.py` as JSON. Airflow's home and SQLite file are in `.airflow/<Compose project>/`. Your own `AIRFLOW_*` variables reach neither Airflow nor the leaf commands.
