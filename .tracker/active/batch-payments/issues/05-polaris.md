# 05: Polaris leaf and catalog setup

Status: resolved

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

- [x] `heavy-run bake -C data-platform/undercurrents/platform/polaris test` passes, with tests that: a table written as `sa-dbt` in `stg` reads back; `sa-dbt` cannot write `raw`; `sa-spark` cannot drop a `raw` table; a drop with purge as `sa-dbt` succeeds.
- [x] `bake up` twice: the second prints "nothing changed" for Polaris.
- [x] Setup on a catalog that lacks the purge property adds it.
- [x] After `bake down` and `bake up` the table is still there.

## Comments

- 2026-12-30, builder: done on `polaris-leaf`. `bake lint`, the leaf's `bake test` (15), `bake test` (123) and `tests/e2e` (5) passed. Choices: one principal role `pr-<name>` and one catalog role `cr-<name>` per principal; each principal also lists namespaces; setup revokes a grant `platform.yaml` does not give. For ticket 06: Polaris vends storage credentials with the store's root key today, and RustFS accepts that. For tickets 07 and 09: the catalog answers with the store's in-network address, so a client on this computer overrides `s3.endpoint` (`HostCatalog` in `tests/helpers.py`).
- 2026-12-30, reviewer (Opus, not the builder): land. All three principals matched the spec in all six namespaces, setup killed after each of its 91 writes always finished on the next run, and no secret was printed. Ticket 06 takes five small findings (a role ARN on an existing catalog, a test of the full grant list, two error messages, table-level grants). Known limit: setup revokes only within the `cr-<name>` roles, so a principal removed from `platform.yaml` keeps its login and grants.
