# 14: Simulator writes a day to Postgres

Status: ready-for-agent

Blocked by: 04, 13

Size: about 450 lines

Risk: low

**Goal:** `simulate --logical-date D --seed N` writes one day to database `payments`, once.

**Owns:** `data-platform/generation/payments-service/**`.

**Build:**

- `schema.sql` with the spec's OLTP tables, embedded in the binary and applied with `CREATE TABLE IF NOT EXISTS`.
- `cmd/payments-simulator` with the flags in the spec, reading the current state, calling the package and writing everything in one transaction.
- The rules in "Order of dates".
- Service `payments-simulator` and the leaf command `simulate`, which builds the binary in the Go image and runs it on the project's network. The connection string goes in by environment, not as an argument.

**Port:** nothing.

**Tests, at which seam:** the leaf's command against the Postgres leaf.

**Acceptance:**

- [ ] `heavy-run bake -C data-platform/generation/payments-service test` passes, with tests that: two days give 2,000 payments and 2 rows in `simulated_day`; a rerun of either day exits 0 and changes no row; skipping a day exits 1 and names the expected date; a run that fails half way leaves no row of that day.
- [ ] A rerun of a day with another seed exits 1 and changes nothing.
- [ ] Column names, types and nullability in Postgres equal the spec's table, compared from `information_schema`.
- [ ] `sa_spark` can read every table.

## Comments

- From ticket 13's review: `Simulate` cannot tell that a day was already written. Called for day N with the state of day N or later, it returns other rows and no error, so check `simulated_day` before calling it.
