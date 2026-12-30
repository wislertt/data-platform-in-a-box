# 13: Simulator: one day of payments from a seed

Status: ready-for-agent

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

- [ ] `bake -C data-platform/generation/payments-service test` passes, with tests that: a golden file pins seed 42 for 2026-01-01 and 01-02; the same input gives the same output 10 times; another seed differs; day 2 has exactly one card and one merchant change, each to a different value; no blocked card has an approved payment; a payment sits on `00:00:00Z` for the changed merchant; all five currencies appear and JPY is whole.
- [ ] A 30-day loop passes the same rules.
- [ ] `git grep -nE "time\.Now|os\.Getenv" -- data-platform/generation/payments-service` finds nothing in the package.
- [ ] `bake lint` passes with the glossary change.

## Comments
