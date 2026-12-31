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

- [x] ([CI run](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52875397109), 7 passed) `heavy-run uv run pytest tests/chain` in the leaf passes and shows: day 1 gives one open row per key; day 2, with one changed row, gives one closed and one open row for it, `valid_to` equal to the next `valid_from`; day 2 run again leaves the content hash unchanged; no `__dbt_tmp` table is left.
- [x] A third run after `bake down` and `bake up` still works.
- [x] Under Comments: what works, each setting that had to differ from the spec, and the run time.
- Does not apply, since the snapshot works. If it cannot work: the smallest failing SQL and the error are under Comments, the spec's fallback (`lead(updated_at)`) is run in the same toy project and shown to work, and "Further Notes" of the spec says so. Tickets 16 and 19 then follow the fallback.

## Comments

- From ticket 16's review: prove on Trino that a snapshot recovers from a run that failed half way. Create `dim.<snapshot>__dbt_tmp` by hand before a day's run: the run fails with "already exists" without the pre-hook in the leaf's `dbt_project.yml`, and passes with it. DuckDB cannot show this, since its temporary names carry a timestamp. Checked so far: dbt-trino 1.12.0 uses dbt's default name, and the hook compiles to `"pay"."dim"."card_history__dbt_tmp"` for the `trino` target.
- Builder, the answer: it works. A dbt snapshot keeps history through Trino on Polaris with vended credentials, so tickets 16 and 19 keep the snapshots and the fallback is not needed. The evidence is the proof script's step in [this CI run](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52719572511), which ran the toy project as `sa-dbt` on the real core and Trino:
    - Day 1: one open row for each of the two cards.
    - Day 2, with card 1 changed: its first row closes at `2026-01-02 08:30:00.123456 UTC` and its second row opens at that same time. Card 2 keeps its one open row. `dim` holds no `__dbt_tmp` table.
    - Day 2 again: the content hashes of `dim.toy_card_history` and `dim.toy_card` do not change.
    - Day 3, after `bake down` and `bake up`: card 1 has three rows, the first two closed. Card 2 still has one open row.
    - The whole dbt leaf also built on Trino for its four fixture days, each with 166 passed and 0 errors. `dim.card` and `dim.merchant` then hold 6 rows each, 3 of them closed.
    - The fallback, `lead(updated_at)`, gave the same intervals on days 1 and 2.
- Builder, settings that differ from the spec: one addition, the snapshots' `+pre_hook`, which drops a leftover `__dbt_tmp` table. It is not in the spec's dbt settings.
- Builder, run times on that CI runner: a toy build took 7 to 14 s, a build of the whole leaf 22 to 30 s, the core's start 21 s and Trino's start 11 to 28 s.
- Builder, the regression tests: all 7 tests of `tests/chain` pass in [this CI run](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52875397109), in 243 s. They also show that a snapshot recovers from a leftover `__dbt_tmp` table with the pre-hook and fails without it, which ticket 16's review asked for.
- Builder, an earlier failure in setup: the test ran `bake` in the Trino leaf before that leaf had a `.venv`, so bakefile restarted on the root's Python, which lacks `trino_engine`. The test's helper now syncs such a leaf first. The cause is a [bakefile defect](https://github.com/wislertt/bakefile/issues/324); this repo stays as it is.
- Builder: the last box does not apply, since the snapshot works.
- Reviewed by a legate reviewer (Claude Opus 5.6), 2026-12-31: origin/autopilot...6f13965. Verdict: land after a 7 of 7 chain run on 6f13965 and the ticket's Comments are updated; no blocking code finding.
