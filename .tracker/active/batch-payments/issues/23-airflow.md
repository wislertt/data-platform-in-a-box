# 23: Airflow runs 2-batch (may be dropped)

Status: resolved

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

- [x] `bake -C data-platform/undercurrents/orchestration test` passes without Docker.
- [x] `heavy-run uv run pytest tests/e2e/test_airflow.py`: 2026-01-01 with `--orchestrator airflow` gives the same content hashes in `dim`, `fact` and `mart` as the default.
- [x] A failing step fails the command, and Trino is stopped.
- [x] CI is green, and `2-batch` without the option is unchanged.

## Comments

- 2026-12-30, builder: built on `airflow-dag`. No box is ticked yet, because they wait for CI. `foreach-test` runs the leaf's tests. `e2e` runs `tests/e2e/test_airflow.py`. The choices:
    - Root `bake` stops Trino again after Airflow, because a task swallows Ctrl-C.
    - A running Trino gets no `up` or `down` task.
    - An `ECB_SOURCE` with a login or a query is refused, since Airflow logs the arguments.
    - The teardown keeps `on_failure_fail_dagrun` off, because on it hides a failed build. So `dags-test` fails on the failed step's own status.
    - Airflow runs on the host, so the stage's container memory limit does not count it.
- 2026-12-31, builder: merged ticket 20 (`3f1e8e9`). One line outside "Owns": the `e2e` stub in `scripts/bakefile/mixins/measure.py` now names `orchestrator`, because `ty` refuses a stub with fewer parameters than the command. Recommendation: keep it.
- Reviewed by a legate reviewer (Claude Opus 5.6), 2026-12-31: `41eecec` (against its first parent) and `22bda45`. Verdict: fix first (UTC logical date, Airflow home per Compose project), then land once `e2e` is green.
- 2026-12-31, builder: fixed the review's findings after merging `join-site` at `61b6c6f`. The "Build" line above is wrong on one point for Airflow 3.4.1: a bare trigger stores no `logical_date`, so its step fails and says how to pass one. The README says so.
- 2026-12-31, builder: for the owner to accept: `--orchestrator airflow` refuses any `ECB_SOURCE` URL with a query, even one with no secret in it. It fails safely, and `--orchestrator bake` still takes it.
- 2026-12-31, main chat: all green in [run 52879339261](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52879339261) on `9219056`. `foreach-test` ran the leaf's 12 tests, none of which uses Docker. `e2e` ran the three tests in `tests/e2e/test_airflow.py` (same hashes, no secret kept, a failing step) and the `2-batch` tests without the option. Ticket 21's landed code came in after that run.
