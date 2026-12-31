# 16: dbt project: history, fact and mart

Status: resolved

Blocked by: 15

Size: about 600 lines

Risk: medium: depends on the proof in 08

**Goal:** the dbt project builds `dim`, `fact.payment` and `mart.payment_daily` on the same fixtures.

**Owns:** `data-platform/producer/2-transformation/dbt/**`, except `tests/chain/`.

**Build:** the two snapshots, `dim.card`, `dim.merchant`, `fact.payment`, `mart.payment_daily`, and every test in the spec's "dbt tests". Read ticket 08's Comments first when it is resolved, and take over its settings. When it is not resolved, go on with the spec's.

**Port:** nothing.

**Tests, at which seam:** `build-day` on the DuckDB target for four days.

**Acceptance:**

- [x] `bake -C data-platform/producer/2-transformation/dbt test` passes without Docker, with tests that: each history has 3 closed rows after day 4; the payment at `00:00:00Z` on a change day joins the new row, and one at `23:59:59.999999Z` the day before joins the old one; a merchant's earlier payments keep their old risk category in the mart after the change.
- [x] Building day 4 again, and day 2 again after day 4, changes no content hash outside `_loaded_at`.
- [x] Two fresh builds give the same hashes for `dim`, `fact` and `mart`.
- [x] Each singular test is seen to fail once on a broken fixture. The builder lists the five under Comments.

## Comments

- Implement run for ticket 16: built with the spec's settings, since ticket 08 is not resolved. No file outside "Owns" changed but this ticket. Not run: anything against a real Trino (tickets 08 and 19), CI.
- The five singular tests in `data_tests/`, each seen to fail on a broken copy of the leaf, which was then deleted:
    1. `fact_has_every_stg_payment`: one payment row duplicated in `oltp_payments.csv`.
    2. `no_rate_dated_after_the_payment`: a payment of 01-01 with `_logical_date` 01-03.
    3. `mart_sums_equal_the_fact`: a payment on a merchant that does not exist.
    4. `no_overlapping_intervals`: a second version of `mer_000003` inserted into `dim.merchant_history`, inside the first one's interval.
    5. `one_current_row_per_entity`: `is_current` set to false for `card_000003` in `dim.card`. Closing its history row does not do it: the next build heals the history.
- Checked on DuckDB only, for ticket 08: the two snapshots (timestamp strategy, `hard_deletes: ignore`, renamed meta columns, `_source` from `this` inside a snapshot, the alias macro naming `dim.card_history`).
- Checked on DuckDB only, for ticket 19: `utc_date` (`cast(x at time zone 'UTC' as date)`); the enforced contracts with `boolean`, `bigint` and `decimal(18, 2)`; `count(case ...)`; the singular tests' `full join` and `is distinct from`; the `relationships` and `accepted_values` tests. `dbt parse --target trino` passes.
- Expected, not checked: `card_sk` and `merchant_sk` differ between DuckDB and Trino, which write a timestamp as text differently before `md5`. Ticket 19 should not compare them across engines.
- When an entity changes twice between two successful builds, the version between is lost from its history. Since the review, `history_has_every_stg_version` fails that build. The way back is in the test's file: drop both histories and build every landed date again, oldest first.
- Fixed after the review: both snapshots read only versions first seen by the logical date, so building in order gives every version back. The tests compare complete rows of `fact.payment`, both dims and the mart with values written by hand. A pre-hook drops the temporary table that a failed snapshot leaves on Trino, which ticket 08 proves.
- 2026-12-30, reviewer (Opus, not the builder): land. Rebuilt four days on DuckDB in a copy: rerunning old days changes nothing, and dropping both histories and building every day again gives the same tables. The hand-written rows of `fact.payment` and the mart match a separate script over the raw files. Known limit: if a card or merchant ever first appears after day 1, the way back fails on the days before it and passes from that day on, with nothing lost; continue past those failures. The spec creates every card and merchant on day 1.
