# 23: Airflow runs 2-batch (may be dropped)

Status: ready-for-agent

Blocked by: 22

Size: about 450 lines

Risk: medium: optional

**Goal:** the steps of `2-batch` also run as an Airflow DAG for one logical date.

**Drop it when** two honest tries do not give a green run, or a stage goes over the memory limit with it. Then set `Status: wontfix`, write why under Comments, and leave nothing in the repo. Nothing else depends on this ticket.

**Owns:** `data-platform/undercurrents/orchestration/**`, root `bakefile.py`, `pyproject.toml`, `uv.lock`, `scripts/bakefile/{locations,stages}.py`, `tests/test_e2e.py`, `tests/e2e/test_airflow.py`, and the Airflow lines in `docs/reference/architecture.md` and `docs/reference/roadmap.md`.

**Build:**

- A Python leaf with `apache-airflow` 3.4.1 on Python 3.14 (it does not support 3.15), its home and SQLite file in a gitignored folder, telemetry and example DAGs off.
- DAG `batch_payments`, one task per step of `2-batch`, each calling the same leaf command. The list of steps has one source, `stages.py`, handed over as JSON.
- `bake e2e 2-batch --orchestrator airflow` runs `airflow dags test batch_payments D`. The default stays `bake`.
- The day of data is the date passed in. For a later schedule the DAG uses `CronTriggerTimetable` with a one-day `interval`, and the leaf's README line says that a bare trigger's `logical_date` is the run day.

**Port:** nothing.

**Tests, at which seam:** the DAG's import and task order without a run; one real day.

**Acceptance:**

- [ ] `bake -C data-platform/undercurrents/orchestration test` passes without Docker.
- [ ] `heavy-run uv run pytest tests/e2e/test_airflow.py`: 2026-01-01 with `--orchestrator airflow` gives the same content hashes in `dim`, `fact` and `mart` as the default.
- [ ] A failing step fails the command, and Trino is stopped.
- [ ] CI is green, and `2-batch` without the option is unchanged.

## Comments
