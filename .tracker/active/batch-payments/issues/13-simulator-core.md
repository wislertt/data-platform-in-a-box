# 13: Simulator: one day of payments from a seed

Status: resolved

Blocked by: 03

Size: about 600 lines of Go

Risk: low

**Goal:** a pure Go package turns a seed and a logical date into the population, the day's changes and the day's payments.

**Owns:** `data-platform/generation/payments-service/**`, `GLOSSARY.md`.

**Build:**

- `go.mod`, the Go image pinned in `images.yaml`, and `lint` (`go vet`, `gofmt -l`) and `test` (`go test ./...`) in that image, with the caches in the gitignored `.cache/`, run as the calling user.
- Package `simulator`, following the spec's "Simulator". It takes the current state (cards and merchants) as a value, returns new rows and changes, and touches no database, clock or environment.
- Amounts are integer minor units inside, and become `numeric(12,2)` text at the edge.
- In `GLOSSARY.md`, under "Business", in the file's own format: "**Simulator**: The program that plays the business: it creates customers, cards, merchants and payments for one logical date."

**Port:** nothing. The first attempt had no simulator.

**Tests, at which seam:** the package's public function.

**Acceptance:**

- [x] `bake -C data-platform/generation/payments-service test` passes, with tests that: a golden file pins seed 42 for 2026-01-01 and 01-02; the same input gives the same output 10 times; another seed differs; day 2 has exactly one card and one merchant change, each to a different value; no blocked card has an approved payment; a payment sits on `00:00:00Z` for the changed merchant; all five currencies appear and JPY is whole.
- [x] A 30-day loop passes the same rules.
- [x] `git grep -nE "time\.Now|os\.Getenv" -- data-platform/generation/payments-service` finds nothing in the package.
- [x] `bake lint` passes with the glossary change.

## Comments

2026-12-30, builder: done on `simulator`, with ticket 03 (`d28dba3`) merged in. The leaf's `test` and `lint`, root `bake lint` and root `bake test` passed, and the `git grep` finds nothing. Ticket 14's Postgres was not touched.

- For ticket 14: `simulator.Simulate(state, date, seed, count)` returns a `Day` with `Customers`, `Cards`, `Merchants` and `Payments`. Each row is new or replaces the row with its id, so one upsert per table writes any day. `State` takes every column of `card` and `merchant`, in any order, and is empty on the first day. `date` is a UTC midnight, `Amount.String()` is the `numeric(12,2)` text, and a nil `DeclineReason` is NULL.
- `Simulate` refuses a date before 2026-01-01, fewer than 5 payments, and a state with only cards or only merchants. The "Order of dates" rules stay with ticket 14.
- The golden files are one CSV per table per day, in the spec's column names, under `simulator/testdata/seed42/`. A test judges them by the spec's rules without calling the simulator. Regenerate with `go test ./simulator -run Golden -update` in the Go image.
- The leaf's `lint` and `test` run `docker run`, so both need Docker.
- Before `ede8b24` (now merged in), two cases of `test_the_run_starts_the_core_and_stops_only_what_was_down` in `tests/test_e2e.py` failed when the core leaves had no `.venv`. Nothing is left to do.
