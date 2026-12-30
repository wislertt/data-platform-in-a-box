# 05: Polaris leaf and catalog setup

Status: ready-for-agent

Blocked by: 04

Size: about 600 lines

Risk: medium: local secrets

**Goal:** `bake up` leaves a catalog `pay` with the six namespaces, the principals and their grants, on Postgres.

**Owns:** `data-platform/undercurrents/platform/polaris/**`.

**Build:**

- Services `polaris-bootstrap` and `polaris`, with the metastore in database `polaris`.
- `setup.py`: the idempotent setup through Polaris's REST APIs, from `platform.yaml`. It prints each change, or "nothing changed".
- Grants as in the spec: the writer role of `raw` lacks `TABLE_DROP`.
- Both catalog properties in the spec's "Names, users and grants".
- For this ticket Polaris reaches the store with the store's root key. Ticket 06 removes that.

**Port:** `undercurrents/platform/core/polaris.py` (267 lines), `core/catalog.py`, and the Polaris services of `undercurrents/platform/compose.yaml`.

**Tests, at which seam:** the Iceberg REST catalog, with PyIceberg as a dev dependency. No test calls a private function of `setup.py`.

**Acceptance:**

- [ ] `heavy-run bake -C data-platform/undercurrents/platform/polaris test` passes, with tests that: a table written as `sa-dbt` in `stg` reads back; `sa-dbt` cannot write `raw`; `sa-spark` cannot drop a `raw` table; a drop with purge as `sa-dbt` succeeds.
- [ ] `bake up` twice: the second prints "nothing changed" for Polaris.
- [ ] Setup on a catalog that lacks the purge property adds it.
- [ ] After `bake down` and `bake up` the table is still there.

## Comments
