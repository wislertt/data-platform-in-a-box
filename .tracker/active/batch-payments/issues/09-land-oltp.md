# 09: Spark lands the OLTP tables in raw

Status: resolved

Blocked by: 04, 06

Size: about 600 lines

Risk: medium: raw is append-only

**Goal:** `land-oltp` copies one logical date from Postgres to `raw.oltp_payments`, `raw.oltp_cards` and `raw.oltp_merchants`, once.

**Owns:** `data-platform/producer/1-ingestion/batch-ingest/**`, except the hello files, which stay until ticket 20.

**Build:**

- One-shot service `spark` with driver memory 1 GB (first guess), exiting when the job ends.
- Jars from the leaf's `images.yaml`, downloaded once to the gitignored `.jars/`, checked against their SHA-256, and mounted read-only. No `--packages`, and no Docker volume.
- One Spark job that takes a table list, so ticket 17 reuses the session and the write. Session time zone UTC. The write creates the table when missing and inserts only when the day is absent.
- Tables, columns, `_source` and the refusals in "Order of dates" as the spec says. Payments use a half-open range on `created_at`.

**Port:** `undercurrents/platform/stages/batch/spark/load_hello.py` (74 lines) and the `spark` service of `stages/batch/compose.yaml`, on `origin/backup/p0-foundations`.

**Tests, at which seam:** the leaf's command. The tests create the contract's OLTP tables from `tests/oltp.sql`, a copy of the spec's table, and read `raw` with PyIceberg. They need no simulator.

**Acceptance:**

- [x] `heavy-run bake -C data-platform/producer/1-ingestion/batch-ingest test` passes, with tests that: payments at `D 00:00:00Z` land on D and at `D+1 00:00:00Z` do not; sums per currency equal Postgres; a rerun with another `--loaded-at` adds no row and keeps the old `_loaded_at`; a date missing in `simulated_day` exits 1 and writes nothing.
- [x] A run killed after the first table and started again completes the other two.
- [x] A jar with a wrong hash stops the job before Spark starts.
- [x] The Postgres login is absent from the Spark command line.

## Comments

- 2026-12-30, builder: done on `spark-landing`. CI run https://github.com/wislertt/data-platform-in-a-box/actions/runs/52717974322 passed in full on `76901b4`, whose tree equals `52cacda`. Its `foreach-test` log shows the leaf's `bake test` with 25 passed, none skipped or expected to fail, all 14 of `test_land_oltp.py` among them: the box 1 cases, the killed run and its restart, and the logins on Spark's command line, plus the refusals, a date simulated while the job reads and a changed source type. Box 1 was proven by that CI run; no local leaf run passed in full.
    - Choices: a later simulated date refuses only when a full copy (cards, merchants) lacks the date, since the payments of a date stay true. The full copies are read, then the refusal is asked again before the append. A column whose type differs from the contract exits 1. The Spark container has one name per project, so a second job cannot run beside a live one. `land-oltp` exits 1 when Polaris is not running. Logins reach Spark by environment, and Spark reaches the store with vended credentials only.
    - For ticket 17: `add_day` in `spark_job/land.py` is the daily append for any rows and `_source`, and `SparkCompose.run` takes read-only `mounts`.
    - Known limit (by reading, not run): a date with no payments has no rows to find, so a rerun may add an empty snapshot, never a row.
    - `tests/helpers.py`, which the hello tests share, gained an optional `env` argument on `bake`.
