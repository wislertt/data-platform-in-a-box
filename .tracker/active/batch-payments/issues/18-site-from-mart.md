# 18: Site: export through Trino and the payments page

Status: ready-for-agent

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

- [ ] `heavy-run bake -C data-platform/consumer/site test` passes, with tests that: the page's numbers equal the inserted ones to the cent; a result of more than one Trino page is complete; an empty table exits 1 with a clear message.
- [ ] The built page has every test id in the spec, and every absolute link starts with the base path.
- [ ] `heavy-run uv run pytest tests/e2e` still passes, on the hello page.

## Comments
