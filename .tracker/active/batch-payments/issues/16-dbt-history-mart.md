# 16: dbt project: history, fact and mart

Status: ready-for-agent

Blocked by: 15

Size: about 600 lines

Risk: medium: depends on the proof in 08

**Goal:** the dbt project builds `dim`, `fact.payment` and `mart.payment_daily` on the same fixtures.

**Owns:** `data-platform/producer/2-transformation/dbt/**`, except `tests/chain/`.

**Build:** the two snapshots, `dim.card`, `dim.merchant`, `fact.payment`, `mart.payment_daily`, and every test in the spec's "dbt tests". Read ticket 08's Comments first when it is resolved, and take over its settings. When it is not resolved, go on with the spec's.

**Port:** nothing.

**Tests, at which seam:** `build-day` on the DuckDB target for four days.

**Acceptance:**

- [ ] `bake -C data-platform/producer/2-transformation/dbt test` passes without Docker, with tests that: each history has 3 closed rows after day 4; the payment at `00:00:00Z` on a change day joins the new row, and one at `23:59:59.999999Z` the day before joins the old one; a merchant's earlier payments keep their old risk category in the mart after the change.
- [ ] Building day 4 again, and day 2 again after day 4, changes no content hash outside `_loaded_at`.
- [ ] Two fresh builds give the same hashes for `dim`, `fact` and `mart`.
- [ ] Each singular test is seen to fail once on a broken fixture. The builder lists the five under Comments.

## Comments
