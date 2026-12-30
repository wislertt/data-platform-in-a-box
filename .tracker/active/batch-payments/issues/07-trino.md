# 07: Trino leaf and bake query

Status: ready-for-agent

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

- [ ] `heavy-run bake -C data-platform/undercurrents/platform/trino test` passes, with tests that: as `sa-dbt`, `CREATE TABLE`, `INSERT`, `MERGE`, `CREATE OR REPLACE TABLE AS` and `DROP TABLE` work in `int`; as `sa-trino`, a read of `mart` works and a write is refused; as `sa-dbt`, a write to `raw` is refused.
- [ ] `bake query trino --sql "select 1" --sql "select cast(1.10 as decimal(12,2))" --out FILE` writes two results, the second as the string `1.10`.
- [ ] After it, `docker ps` shows no Trino that was not there before.

## Comments
