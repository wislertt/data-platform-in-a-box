# 19: Join: the real chain in 2-batch

Status: ready-for-agent

Blocked by: 01, 08, 09, 14, 16, 17

Size: about 400 lines

Risk: medium: first time all parts meet

**Goal:** `bake e2e 2-batch --logical-date D` runs the six steps in the spec's "Stages". The hello write still runs first, so the site keeps working.

**Owns:** `scripts/bakefile/stages.py`, root `bakefile.py`, `tests/test_e2e.py`, `tests/e2e/test_batch_payments.py`, and in the dbt leaf the files the Trino target needs changed.

**Build:** the steps, the settings `SIMULATOR_SEED` and `ECB_SOURCE` passed to them, and Trino stopped when dbt fails. Fix what fails between lanes in the leaf that breaks the contract, and say so under Comments.

**Port:** the shape of `tests/e2e/test_batch_stage.py` (76 lines), on `origin/backup/p0-foundations`.

**Tests, at which seam:** root commands only. `test_e2e.py` checks the list of steps without Docker.

**Acceptance:**

- [ ] `heavy-run uv run pytest tests/e2e/test_batch_payments.py` passes for 2026-01-01 and 01-02: counts and sums per currency agree in Postgres, `raw` and `fact.payment`, a rerun of 01-02 changes no hash, and `mart.payment_daily` adds up.
- [ ] `amount_eur` for the dbt leaf's fixture payments is the same in Trino as in DuckDB.
- [ ] A forced dbt failure exits non-zero and leaves no Trino running.
- [ ] `docker ps` during dbt shows no Spark container.
- [ ] `heavy-run bake measure 2-batch --logical-date 2026-01-01 --out FILE` is under the limit once ticket 10 is resolved. The number and the seconds per step are under Comments.

## Comments

- From ticket 03: the stage must stop the Trino it starts itself. When a service of the project was already running, the cleanup of `bake e2e` covers core leaves only.
- From ticket 15's review: with an enforced contract, dbt-trino runs `create or replace table`, then a separate `insert`. A failure between them leaves that table empty until the next run, so a failed dbt step means "rerun the day".
- From ticket 16's review: when the build of a date failed or was skipped, rerun it before landing the next date. Otherwise `history_has_every_stg_version` can fail the next build, and rerunning the skipped date alone does not repair it. The way back is in that test's file.
