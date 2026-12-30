# 01: Acceptance tests

Status: resolved

Blocked by: none

Size: about 550 lines

Risk: low

**Goal:** the spec's done checks D1 to D8 exist as tests before anything they test. The agent on this ticket builds nothing else in the milestone.

**Owns:** `tests/acceptance/**`, `tests/test_acceptance_helpers.py`, `tests/fixtures/ecb/exr.csv`, and `scripts/bakefile/mixins/checks.py`, where `--ignore=tests/acceptance` goes beside `--ignore=tests/e2e`.

**Build:**

- `test_four_days.py` (D1, D2, D4, D5), `test_same_seed.py` (D3), `test_memory.py` (D6), `test_no_hello.py` (D8), `long/test_thirty_days.py` (D7). Numbers come from one constants module, each with its done-check id.
- Every test drives the platform only through the commands in the spec's "Root commands" and `bake up`, `bake down`, `bake e2e`. It reads tables only through `bake query --out`, and imports no code of any leaf.
- Pure helpers (content hash, reading the page's numbers, comparing counts and sums, checking the limits) live apart from Docker, so they are tested now.
- `exr.csv`: the ECB request in the spec, for 2025-12-22 to 2026-01-30, stored as received.
- D7 writes one JSON line per day (seconds, archive bytes) to `tests/acceptance/long/build/days.jsonl`, also when it fails.

**Port:** the shape of `tests/e2e/test_p_state.py` and `tests/e2e/test_staged_run.py` from `origin/backup/p0-foundations`. `run_bake` is in `tests/helpers.py` on `autopilot`.

**Tests, at which seam:** helpers as plain unit tests. Each has a case that must fail: one row missing, one amount off by 0.01, a changed `_loaded_at` that must not matter, a link without the base path.

**Acceptance:**

- [x] `uv run pytest tests/test_acceptance_helpers.py` passes without Docker.
- [x] `uv run pytest tests/acceptance --collect-only -q` lists the five files.
- [x] `uv run pytest tests/acceptance/test_no_hello.py` fails today, and names the hello files.
- [x] `bake test` does not run `tests/acceptance/`.
- [x] Each of D1 to D8 is named in at least one test's docstring: `for i in 1 2 3 4 5 6 7 8; do git grep -q "D$i" -- tests/acceptance || echo "D$i missing"; done` prints nothing.
- [x] `exr.csv` has a USD rate of 1.1750 for 2025-12-31 and 1.1721 for 2026-01-02, and no row for 2026-01-01, 01-03 or 01-04.
- [x] The commit is written under Comments, so ticket 21 can diff against it.

## Comments

- Implement run: the tests are the commit that landed this ticket on `autopilot`, recorded there after landing; ticket 21 diffs `tests/acceptance` against it. The Docker tests have never run, because `bake query`, `measure` and `state` do not exist yet. About 1,000 changed lines, not 550.
- Question (07), settled in the spec's "Names, users and grants": the tests read the Trino catalog as `pay`, after `pay.properties`, and pass `--principal sa-dbt` on every Trino query. Recommendation: name the catalog `pay`.
- Question (18), settled in the spec's "The page": the spec does not say which amount `total-amount-eur` and `data-amount-eur` show. Recommendation: `amount_eur`, every attempt; D5 assumes it.
- Question (11, 21), settled in the spec's D7 row: D7 does not say what a day's time covers. Recommendation: `state pull`, `e2e` and `state push`, from no volumes; the test does that.
- Question (11), settled in the spec's "Root commands": D1 and D7 expect `state-d-<number>-<label>.tar.gz` under `STATE_DIR`, and `state list` to print that name. Recommendation: keep both.
- Question (10), settled in the spec's `bake measure` row: D6 requires samples of store, postgres, polaris and trino in each stage, and of spark in `2-batch`, keyed by Compose service. Recommendation: keep, so an empty sample cannot pass.
- Review fixes: D4 now checks that each payment uses the card and merchant version valid at its time, the `amount_eur` formula, all five recorded rates, and the mart by date and risk category. D2 compares every payment, column by column, in Postgres, raw, stg and fact. The accepted-values rules refuse a null, except a `decline_reason` on an approved payment.
