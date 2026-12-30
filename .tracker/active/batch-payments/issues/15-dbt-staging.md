# 15: dbt project: staging and euro amounts

Status: resolved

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

- [x] `bake -C data-platform/producer/2-transformation/dbt test` passes without Docker.
- [x] After day 4, 2026-01-01 uses 2025-12-31, and 01-03 and 01-04 use 2026-01-02, for all five currencies.
- [x] A rate dated after the logical date in the fixture is never chosen.
- [x] An entity copied on four days without a change has one row in `stg`.
- [x] Removing one column's description fails a test in the leaf. dbt itself does not check that.
- [x] `dbt parse --target trino` passes with no Trino running.

## Comments

- Implement run for ticket 15: all boxes passed on DuckDB, `bake test` in the leaf (10 passed) with ticket 03 (`d28dba3`) merged in. Not run: anything against a real Trino (ticket 19), `build-day --trino-url`, CI.
- Choices: pytest files in `tests/unit/`, so `bake test` leaves `tests/chain/` to ticket 08; dbt singular tests in `data_tests/`; model files `stg__<name>.sql` with an alias macro; `day_has_its_rates` fails a day that has no rates; owner is `producer`. No file outside "Owns" changed.
- For ticket 03: `tests/test_e2e.py` at the root fails two cases ("store up", "only trino up") in a checkout whose core leaves have no `.venv`, because `_run_leaf` records its `uv sync` as a command. Recommendation: stub `_sync_leaf` in that test. It passed here (123 tests) after syncing `object-store`, `postgres` and `polaris`. Settled by `ede8b24`.
