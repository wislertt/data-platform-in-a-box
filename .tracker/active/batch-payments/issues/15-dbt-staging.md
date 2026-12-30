# 15: dbt project: staging and euro amounts

Status: ready-for-agent

Blocked by: 03

Size: about 600 lines

Risk: low

**Goal:** the dbt project builds `stg` and `int` from small fixtures, with no Docker.

**Owns:** `data-platform/producer/2-transformation/dbt/**`, except `tests/chain/`.

**Build:**

- Project, both targets, macros and tests settings as in the spec's "dbt settings". The leaf command `build-day` runs `dbt build` for one day and takes its dates only as arguments.
- Models `stg.payment`, `stg.card`, `stg.merchant`, `stg.fx_rate`, `int.payment_fx_converted`, with contracts, owners, descriptions and tests.
- Fixtures: `raw` tables for the four dates as CSV in `tests/fixtures/`, about 12 payments a day over 3 cards, 3 merchants and all five currencies, with one card and one merchant change a day. The rates are the real ones for those dates.
- `test` loads the days one by one and runs `build-day` after each, as the chain will.

**Port:** nothing.

**Tests, at which seam:** `dbt build` on the DuckDB target, plus dbt unit tests for the rate choice and the rounding.

**Acceptance:**

- [ ] `bake -C data-platform/producer/2-transformation/dbt test` passes without Docker.
- [ ] After day 4, 2026-01-01 uses 2025-12-31, and 01-03 and 01-04 use 2026-01-02, for all five currencies.
- [ ] A rate dated after the logical date in the fixture is never chosen.
- [ ] An entity copied on four days without a change has one row in `stg`.
- [ ] Removing one column's description fails a test in the leaf. dbt itself does not check that.
- [ ] `dbt parse --target trino` passes with no Trino running.

## Comments
