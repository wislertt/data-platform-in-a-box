# 07: Trino leaf and bake query

Status: resolved

Blocked by: 06

Size: about 450 lines

Risk: low

**Goal:** Trino reads and writes the catalog as a chosen principal, and `bake query` gives people and tests one way to read both engines.

**Owns:** `data-platform/undercurrents/platform/trino/**`, `scripts/bakefile/mixins/query.py`, `tests/test_query.py`.

**Build:**

- Service `trino`, one node, heap 1 GB, container limit 2 GB (first guesses, ticket 10 measures), a health check, the catalog file `pay.properties` with vended credentials, and the principal from the environment.
- Leaf commands `up --principal`, `down`, `address`, `query`. `up` with another principal than the running one restarts it.
- `query` uses Trino's HTTP protocol through the `trino` Python client.
- `bake query trino|postgres` as in the spec. The Postgres half calls ticket 04's module.

**Port:** `undercurrents/platform/stages/batch/trino/catalog/pay.properties` and the `trino` service of `stages/batch/compose.yaml`, on `origin/backup/p0-foundations`.

**Tests, at which seam:** the leaf's commands against the real core; the mixin with a fake runner for "stops Trino only when it started it", also when the SQL fails.

**Acceptance:**

- [x] `heavy-run bake -C data-platform/undercurrents/platform/trino test` passes, with tests that: as `sa-dbt`, `CREATE TABLE`, `INSERT`, `MERGE`, `CREATE OR REPLACE TABLE AS` and `DROP TABLE` work in `int`; as `sa-trino`, a read of `mart` works and a write is refused; as `sa-dbt`, a write to `raw` is refused.
- [x] `bake query trino --sql "select 1" --sql "select cast(1.10 as decimal(12,2))" --out FILE` writes two results, the second as the string `1.10`.
- [x] After it, `docker ps` shows no Trino that was not there before.

## Comments

- 2026-12-30: `bake query trino` uses a running Trino only as its own principal, read from the container label `dpbox.trino.principal`; with another it exits 1, names it, and says to pass `--principal` or stop it. The leaf's `up --principal` still restarts on another principal. Runs of one Compose project take turns on a lock file in the temp folder. Spec "Contracts" and "Further Notes" updated (tickets 08, 10, 17, 18).
- 2026-12-30: the trino leaf depends on the polaris package for `local_secret`. Trino's timestamps with a zone print as `... UTC`, unlike Postgres's `timestamptz` text, so a comparison across the two needs both cast as in `tests/acceptance/test_four_days.py`.
- 2026-12-30: evidence is [CI run 52715739126](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52715739126), whose tree is that of `9c980b0`: `foreach-test` (the trino leaf's 17 tests on real Docker, among them the writes and refusals of box 1 and `bake query trino` for boxes 2 and 3), `test` (237 passed) and `e2e` (11 passed). Box 1 ran there as `bake foreach test`, not under `heavy-run`. The run's one failure was a Polaris leaf lint from ticket 06, fixed in `310adb4`.
- 2026-12-30: the two timestamp-to-text expressions of `tests/acceptance/test_four_days.py` print the same text on Postgres and Trino: six literal values, whole seconds and fractions, through `bake query` on both, in a local run.
