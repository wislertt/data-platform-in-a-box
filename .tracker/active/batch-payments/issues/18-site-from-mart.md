# 18: Site: export through Trino and the payments page

Status: resolved

Blocked by: 07

Size: about 550 lines

Risk: low

**Goal:** the site leaf can export `mart.payment_daily` through Trino and build the page in the spec, next to the hello page, which stays live until ticket 20.

**Owns:** `data-platform/consumer/site/**`.

**Build:**

- `src/trino.ts`, a small client on Trino's HTTP protocol with the built-in `fetch`, so no new package is needed.
- `src/payments.ts`: export to `exp__payment_daily.parquet` with the DuckDB package the leaf has, and the totals for the page. Money stays decimal text or integer cents, never a JavaScript float.
- The command `export-payments`, and the page `src/pages/payments.astro` with the test ids and the two notes in the spec. The writes use the profile `sa-site`.

**Port:** ideas only, from `consumer/site/src/duckdb/build.ts` on `origin/backup/p0-foundations`.

**Tests, at which seam:** the leaf's commands. The test makes `mart.payment_daily` by SQL through the trino leaf as `sa-dbt`, then exports as `sa-trino`.

**Acceptance:**

- [x] `heavy-run bake -C data-platform/consumer/site test` passes, with tests that: the page's numbers equal the inserted ones to the cent; a result of more than one Trino page is complete; an empty table exits 1 with a clear message.
- [x] The built page has every test id in the spec, and every absolute link starts with the base path.
- [x] `heavy-run uv run pytest tests/e2e` still passes, on the hello page.

## Comments

- 2026-12-30, builder: built on `site-mart`. Choices: `export-payments` takes `--trino-url`, `--exp-bucket`, `--s3-endpoint` and `--network`, the flags ticket 20 gives `export`. The export keeps every column of the mart. The leaf's `test` now also runs `tests/test_payments_chain.py` (pytest) against the real core and Trino, so `bake foreach test` takes longer in this leaf. Root `pyproject.toml` gained one `deptry` `extend_exclude` entry, `data-platform/consumer/site/tests`: deptry read that test as app code and refused its `pytest` and `boto3` imports.
- 2026-12-30, builder, question: today's `5-site` runs no `export-payments`, and `astro build` builds every page, so the payments page says "No payments have been exported yet." when there is no export. Recommendation: ticket 20 makes a missing export fail the build (there is a `TODO` in `payments.astro`).
- 2026-12-30, builder, after review: added `test_export_payments_takes_only_the_sa_site_keys` to root `tests/test_site_leaf.py`, outside "Owns": nothing else fails if the export writes with the root key, and the root tests are where the leaf's commands run without Docker.
- 2026-12-30, builder: CI run https://github.com/wislertt/data-platform-in-a-box/actions/runs/52718447247 passed on the tree of `b22d79a`, and its logs show the tests behind each box ran. `foreach-test` (the leaf's `test`): 19 Node tests, none skipped, and 2 passed in `tests/test_payments_chain.py`, on real Trino: the empty table exits 1 with its message; more than one result page, the page equal to the inserted rows to the cent, the spec's test ids and every absolute link under the base path. `e2e`: 11 passed, none skipped, `test_chain.py` on the hello page among them. The export on real Trino casts every column, `_loaded_at` (`timestamp(6) with time zone`) included, and succeeded; no test compares the `_loaded_at` value it wrote there. CI ran these commands without `heavy-run`, and no local Docker run of them finished.
- 2026-12-30, reviewer: 4530e38 and its fixes in 1afc503 reviewed, good to land once the queued Docker runs pass; left for ticket 20: mask nextUri paths and the remaining secret forms in every Trino error.
