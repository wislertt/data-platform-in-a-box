# 09: Spark lands the OLTP tables in raw

Status: ready-for-agent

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

- [ ] `heavy-run bake -C data-platform/producer/1-ingestion/batch-ingest test` passes, with tests that: payments at `D 00:00:00Z` land on D and at `D+1 00:00:00Z` do not; sums per currency equal Postgres; a rerun with another `--loaded-at` adds no row and keeps the old `_loaded_at`; a date missing in `simulated_day` exits 1 and writes nothing.
- [ ] A run killed after the first table and started again completes the other two.
- [ ] A jar with a wrong hash stops the job before Spark starts.
- [ ] The Postgres login is absent from the Spark command line.

## Comments
