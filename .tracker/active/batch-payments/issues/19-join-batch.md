# 19: Join: the real chain in 2-batch

Status: resolved

Blocked by: 01, 08, 09, 14, 16, 17

Size: about 400 lines

Risk: medium: first time all parts meet

**Goal:** `bake e2e 2-batch --logical-date D` runs the six steps in the spec's "Stages". The hello write still runs first, so the site keeps working.

**Owns:** `scripts/bakefile/stages.py`, root `bakefile.py`, `tests/test_e2e.py`, `tests/e2e/test_batch_payments.py`, and in the dbt leaf the files the Trino target needs changed.

**Build:** the steps, the settings `SIMULATOR_SEED` and `ECB_SOURCE` passed to them, and Trino stopped when dbt fails. Fix what fails between lanes in the leaf that breaks the contract, and say so under Comments.

**Port:** the shape of `tests/e2e/test_batch_stage.py` (76 lines), on `origin/backup/p0-foundations`.

**Tests, at which seam:** root commands only. `test_e2e.py` checks the list of steps without Docker.

**Acceptance:**

- [x] `heavy-run uv run pytest tests/e2e/test_batch_payments.py` passes for 2026-01-01 and 01-02: counts and sums per currency agree in Postgres, `raw` and `fact.payment`, a rerun of 01-02 changes no hash, and `mart.payment_daily` adds up.
- [x] `amount_eur` for the dbt leaf's fixture payments is the same in Trino as in DuckDB.
- [x] A forced dbt failure exits non-zero and leaves no Trino running.
- [x] `docker ps` during dbt shows no Spark container.
- [x] `heavy-run bake measure 2-batch --logical-date 2026-01-01 --out FILE` is under the limit once ticket 10 is resolved. The number and the seconds per step are under Comments.

## Comments

- From ticket 03: the stage must stop the Trino it starts itself. When a service of the project was already running, the cleanup of `bake e2e` covers core leaves only.
- From ticket 15's review: with an enforced contract, dbt-trino runs `create or replace table`, then a separate `insert`. A failure between them leaves that table empty until the next run, so a failed dbt step means "rerun the day".
- From ticket 16's review: when the build of a date failed or was skipped, rerun it before landing the next date. Otherwise `history_has_every_stg_version` can fail the next build, and rerunning the skipped date alone does not repair it. The way back is in that test's file.
- Build, 2026-12-30: the stage asks the trino leaf's `address` for the URL after `up`. It holds the lock of `bake query trino` for the whole stage, so no query stops the Trino dbt is using. A Trino already running as another principal is refused before any job of the stage runs, as `bake query trino` does. A file in `ECB_SOURCE` is made absolute; when the setting is empty, `--source` is left out.
- For ticket 20, which owns `tests/e2e/test_chain.py`: it sets no `ECB_SOURCE`, so from this ticket on it reads the real ECB API. Recommendation: add `ECB_SOURCE` with `tests/fixtures/ecb/exr.csv` to its environment when this ticket merges.
- From the review, 2026-12-30: the stage stops when the trino leaf gives an empty `address`, because dbt would otherwise build on DuckDB and pass. The waiting message in `scripts/bakefile/mixins/query.py` (ticket 07) now names `bake e2e` too, as both hold that lock.
- 2026-12-30, evidence for boxes 1 to 4: the `e2e` job of [CI run 52715828969](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52715828969), on the tree of `9da2f9f`, before autopilot and `measure` were merged in. It ran `pytest tests/e2e -v`, not `heavy-run`: 17 passed, none skipped. The six tests below also passed in [run 52720320202](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52720320202) of `join-site`, whose `e2e` job is red for another test, in `tests/e2e/test_handoff.py`.
    - Box 1: `test_counts_and_sums_agree_from_postgres_to_the_fact`, `test_running_the_last_date_again_changes_no_table` and `test_the_daily_mart_equals_the_source_at_the_recorded_rates`.
    - Box 2: `test_amount_eur_of_the_fixture_payments_is_the_same_as_on_duckdb`. It runs the model's own expression on Trino over the fixture's values, since `sa-dbt` may not write the fixtures to `raw`.
    - Box 3: `test_a_failed_dbt_build_fails_the_stage_and_leaves_no_trino`.
    - Box 4: `test_spark_has_exited_before_trino_starts_and_only_the_core_stays`, which reads `docker ps` about twice a second.
- 2026-12-30, evidence for box 5: `test_the_stage_peaks_under_the_limit[2-batch]` in the `e2e / memory` job of [CI run 52718653671](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52718653671), which runs `bake measure 2-batch --logical-date 2026-01-01`. Total peak 1,678,428,340 bytes of 7,000,000,000, in 125.1 s, longest gap between samples 4.0 s. Peaks in MB: Trino 1,177, Spark 591, Polaris 395, Postgres 62, store 45.
    - That run is of `ci-acceptance`, where ticket 20 has already removed `write-hello`. That step runs on the host, so `bake measure` would not count it. The simulator shows 0 bytes: it ended before a useful sample.
    - Seconds per step are not measured. Read from the first and last log lines of the containers, about: `simulate` to `land-oltp` 17, `land-oltp` to `land-ecb` 19, `land-ecb` to Trino 35, Trino with dbt 32.
- 2026-12-30, merging autopilot: besides the tickets, five code files conflicted, since autopilot holds the squashed form of commits already here. This branch's side was kept in the batch-ingest leaf and `query.py`, and both sides in the root `pyproject.toml`.
- Reviewed by a legate reviewer (Claude Opus 5.6), 2026-12-30: `38f96db` in full, by reading, unit tests and mutations; the merges after it were not reviewed. Verdict: land once the real run passes.
