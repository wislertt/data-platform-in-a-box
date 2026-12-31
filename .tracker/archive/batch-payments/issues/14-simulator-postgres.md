# 14: Simulator writes a day to Postgres

Status: resolved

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

- [x] `heavy-run bake -C data-platform/generation/payments-service test` passes, with tests that: two days give 2,000 payments and 2 rows in `simulated_day`; a rerun of either day exits 0 and changes no row; skipping a day exits 1 and names the expected date; a run that fails half way leaves no row of that day.
- [x] A rerun of a day with another seed exits 1 and changes nothing.
- [x] Column names, types and nullability in Postgres equal the spec's table, compared from `information_schema`.
- [x] `sa_spark` can read every table.

## Comments

- From ticket 13's review: `Simulate` cannot tell that a day was already written. Called for day N with the state of day N or later, it returns other rows and no error, so check `simulated_day` before calling it.

2026-12-30, builder: done on `simulator-postgres`, on top of ticket 04 as landed (`ae06273`). The leaf's `test` (Go tests and 11 Docker tests) and root `bake test` (129) passed. The two-runs-at-once test failed with the advisory lock taken out and passed with it.

- Outside "Owns": `pyproject.toml` has `data-platform/generation/payments-service/tests` in deptry's `extend_exclude`, because the root's deptry checks this leaf (it has no `pyproject.toml`) and read the tests' `import pytest` as production code.
- For ticket 19: run `simulate --logical-date D --seed N` in this leaf with Postgres up. It builds the binary each time, then runs it in Compose service `payments-simulator`. Exit 0 also means "already simulated".
- The leaf now takes `ENV`, `COMPOSE_PROJECT_NAME` and `IMAGE_REGISTRY` as the other leaves do.
- Ticket 13's `git grep` for `os.Getenv` over the whole leaf now finds `cmd/payments-simulator/main.go`, which reads `PAYMENTS_DSN`. Package `simulator` still has none.
- From the review: the leaf's Docker tests now compare every row of the two days with the golden files (day 2's changes over day 1), and check that each day's rows and its `simulated_day` row have one `xmin`.
- A simulator killed with SIGKILL in the middle of an insert left its session, and its advisory lock, in Postgres for over 230 s, so the next run waited ([CI measurement](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52875542050)). The likely cause, not proven, is that the container's network goes away without closing the connection. The simulator now sets TCP keepalives (idle 5 s, interval 5 s, count 3) and `tcp_user_timeout` (20 s) on its session, and a Docker test kills a run and starts its day again. [Measured in CI](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52877009518): with the keepalives alone the session is gone within 24 s of the kill, and the next run finishes. `tcp_user_timeout` alone does not help here; it stays for a kill while Postgres has unanswered data on the way, when keepalives do not run. That case is reasoned, not measured.
- Reviewed by a legate reviewer (Claude Opus 5.6), 2026-12-30. Verdict: fix first, in tests only; fixed in `a09221b`.
