# 08: Proof: two days of dbt history on Polaris

Status: ready-for-agent

Blocked by: 07

Size: about 250 lines

Risk: high: unproven, tests an approved choice

**Goal:** know early whether a dbt snapshot keeps history through Trino on Polaris with vended credentials.

**Owns:** `data-platform/producer/2-transformation/dbt/tests/chain/**`. Ticket 15 owns the rest of the leaf and does not touch this folder.

**Build:** a toy dbt project inside `tests/chain/toy_project/`, with the settings in the spec's "dbt settings": one source table, one snapshot, one table model with an enforced contract on top. A test runs it as `sa-dbt` for two days against the real core and Trino. The test stays as a regression test, marked `chain`, which the leaf's `test` command skips and its `test-chain` command runs. Put `test-chain` in `tests/chain/run.py`, which the leaf's bakefile can call later.

**Port:** nothing. The [dbt-trino snapshot tests](https://github.com/starburstdata/dbt-trino/tree/master/tests/functional/adapter) show the upstream shape.

**Tests, at which seam:** `dbt build` on the outside, `query` on the trino leaf to read the result.

**Acceptance:**

- [ ] `heavy-run uv run pytest tests/chain` in the leaf passes and shows: day 1 gives one open row per key; day 2, with one changed row, gives one closed and one open row for it, `valid_to` equal to the next `valid_from`; day 2 run again leaves the content hash unchanged; no `__dbt_tmp` table is left.
- [ ] A third run after `bake down` and `bake up` still works.
- [ ] Under Comments: what works, each setting that had to differ from the spec, and the run time.
- [ ] If it cannot work: the smallest failing SQL and the error are under Comments, the spec's fallback (`lead(updated_at)`) is run in the same toy project and shown to work, and "Further Notes" of the spec says so. Tickets 16 and 19 then follow the fallback.

## Comments

- From ticket 16's review: prove on Trino that a snapshot recovers from a run that failed half way. Create `dim.<snapshot>__dbt_tmp` by hand before a day's run: the run fails with "already exists" without the pre-hook in the leaf's `dbt_project.yml`, and passes with it. DuckDB cannot show this, since its temporary names carry a timestamp. Checked so far: dbt-trino 1.12.0 uses dbt's default name, and the hook compiles to `"pay"."dim"."card_history__dbt_tmp"` for the `trino` target.
