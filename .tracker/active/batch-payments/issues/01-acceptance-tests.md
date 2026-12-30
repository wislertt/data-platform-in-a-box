# 01: Acceptance tests

Status: ready-for-agent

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

- [ ] `uv run pytest tests/test_acceptance_helpers.py` passes without Docker.
- [ ] `uv run pytest tests/acceptance --collect-only -q` lists the five files.
- [ ] `uv run pytest tests/acceptance/test_no_hello.py` fails today, and names the hello files.
- [ ] `bake test` does not run `tests/acceptance/`.
- [ ] Each of D1 to D8 is named in at least one test's docstring: `for i in 1 2 3 4 5 6 7 8; do git grep -q "D$i" -- tests/acceptance || echo "D$i missing"; done` prints nothing.
- [ ] `exr.csv` has a USD rate of 1.1750 for 2025-12-31 and 1.1721 for 2026-01-02, and no row for 2026-01-01, 01-03 or 01-04.
- [ ] The commit is written under Comments, so ticket 21 can diff against it.

## Comments
