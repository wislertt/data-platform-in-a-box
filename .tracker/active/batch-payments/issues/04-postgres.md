# 04: Postgres leaf

Status: resolved

Blocked by: 03

Size: about 350 lines

Risk: medium: local secrets

**Goal:** `bake up` starts one Postgres with the databases `polaris` and `payments` and their roles.

**Owns:** `data-platform/undercurrents/platform/postgres/**`, and the Postgres half of `bake query`: `scripts/bakefile/query_postgres.py`. Ticket 07 owns the mixin that calls it.

**Build:**

- Service `postgres` with a health check, volume `postgres-data`, `max_wal_size=128MB` (so the log does not grow the stored state) and time zone UTC.
- A setup step run by every `up`: the two databases, schema `polaris_schema` in `polaris`, the three roles, and default privileges that let `sa_spark` read every table `sa_payments` creates. Running it again changes nothing. It does not rely on the image's init folder, which runs only on an empty volume.
- Leaf commands `address` and `query --sql ... --out FILE`, as the spec's `bake query postgres` describes. The leaf reaches Postgres with `psql` inside the container, so no Python driver is added.

**Port:** service and health check from `undercurrents/platform/compose.yaml`, on `origin/backup/p0-foundations`; `spike/postgres/create-polaris-schema.sql` on `origin/backup/prototype/version-matrix`.

**Tests, at which seam:** the running container, through the leaf's commands.

**Acceptance:**

- [x] `heavy-run bake -C data-platform/undercurrents/platform/postgres test` passes, with tests that: `up` twice reports no change the second time; `sa_spark` reads a table `sa_payments` made, and its insert is refused; data survives `down` and `up`.
- [x] `query --out` returns a decimal, a date and a null as the spec says.
- [x] No password is printed by `up`.

## Comments

- 2026-12-30, builder: done on `postgres-leaf`. `bake lint`, the leaf's `bake test` (12), `bake test` (110) and `tests/e2e` (5) passed. The roles and what each owns or reads come from `platform.yaml`; `polaris_schema` belongs to `sa_polaris`. For ticket 07: call `query_postgres(self._run_leaf, sql, out)` from `scripts/bakefile/query_postgres.py`. For ticket 05 and 14: in the network, log in at `postgres:5432` with the password `<name>-local-secret`.
- 2026-12-30, fixer: fixed the five review findings. `query` now refuses a `--sql` that is not exactly one whole statement, before any of it runs, and a `--out` whose folder is missing. Both exit 1 with a message. The JSON is unchanged.
