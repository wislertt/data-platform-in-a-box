# 20: Join: the payments page, and hello removed

Status: resolved

Blocked by: 18, 19

Size: about 450 lines, mostly deletions

Risk: medium: replaces the live page

**Goal:** `5-site` shows the payments, and no hello code is left.

**Owns:** `scripts/bakefile/stages.py`, root `bakefile.py`, `data-platform/consumer/site/**`, `data-platform/producer/1-ingestion/batch-ingest/**`, `tests/test_e2e.py`, `tests/test_site_leaf.py`, `tests/e2e/{test_chain,test_handoff}.py`.

**Build:**

- `5-site` as in the spec's "Stages". `export-payments` becomes `export`, and the payments page becomes the index page.
- `write-hello`, `hello.py`, `hello.ts`, their tests, and `pyarrow` in batch-ingest when nothing else uses it, are deleted.
- `test_chain.py` checks the payments page for two dates and the links. `test_handoff.py` checks that both volumes travel between the two stages.

**Port:** nothing.

**Tests, at which seam:** root commands and the built HTML.

**Acceptance:**

- [x] `uv run pytest tests/acceptance/test_no_hello.py` passes.
- [x] ([CI run](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52874905350), 18 passed) `heavy-run uv run pytest tests/e2e/test_chain.py` and `heavy-run uv run pytest tests/e2e/test_handoff.py` pass.
- [x] `heavy-run uv run pytest tests/acceptance/test_four_days.py` passes if ticket 11 is resolved. Otherwise ticket 21 runs it.
- [x] `bake lint`, `bake test` and `heavy-run bake foreach test` pass.

## Comments

- 2026-12-30, from ticket 18's review: a missing export fails the build, and `export-payments`' four flags stay.
- 2026-12-30, from ticket 18's review: `build` still reads with the root key, so switch it to the profile `sa-site`.
- 2026-12-30, from ticket 18's review: stop Trino even when `export` fails.
- 2026-12-30, from ticket 18's review: `test_payments_chain.py` must change, since its fixture runs `bake e2e`, which will then create and export the mart itself.
- 2026-12-30, from ticket 18's second review: every Trino error must go through `shown()` in `src/trino.ts`, Trino's own message included. It must also mask `/v1/statement/...` paths, `secret key: x`, `X-Amz-Signature=x`, escaped JSON such as `\"password\":\"x\"`, and a login inside `TRINO_URL`. Add a test that a `nextUri` never shows.
- 2026-12-30, from ticket 10: the site's Node jobs start with `docker run` and no Compose labels, so `bake measure` does not count them. Add the labels.
- 2026-12-30, from ticket 10: `bake measure` counts only containers with Compose labels. Give the `docker run` of the site's Node jobs `--label com.docker.compose.project=<project>`, `--label com.docker.compose.service=site` and `--label com.docker.compose.oneoff=True`.
- 2026-12-30, ticket 20, implementer: the points above are built. The site's Node jobs carry `com.docker.compose.project` and `service=site` and `oneoff=True`. The `TrinoError` constructor masks every message and keeps its first 300 characters. The hello object was the only thing the site's Node tests needed a store for, so `bake test` in the site leaf starts none and `@aws-sdk/client-s3` is gone. `test_chain.py` now runs the full chain twice and no longer reruns a date (`test_batch_payments.py` and `test_four_days.py` prove a rerun changes no table); the stage handoff moved to `test_handoff.py`, as one `2-batch` run and two `5-site` runs, with `ECB_SOURCE` on the recorded file. The roadmap and ADR 0006 still name hello as plan and history. Real Docker runs are queued.
- 2026-12-30, for ticket 22: `CONTRIBUTING.md` is the owner's and is not changed here. Wanted wording for its `tests/e2e/` line: "`tests/e2e/`: the e2e tests, which `bake test` skips. With Docker running, run them with `uv run pytest tests/e2e`. `test_chain.py` runs `bake e2e` for two logical dates in a Compose project of its own; the other files cover stage `2-batch`, `bake handoff` and `bake state`."
- 2026-12-30, for ticket 22: `docs/reference/architecture.md` is edited here, outside this ticket's Owns, where it still described the hello stubs.
- 2026-12-31, ticket 20, implementer: CI proof for the ticked boxes. Run 52718653671 (`ca84e2e` in `ci-acceptance`): `test_no_file_says_hello` in job `e2e / repo-checks`, and job `e2e / four-days`. Run 52720320202 (`8c1c737`): jobs `lint`, `foreach-lint`, `test` and `foreach-test`. The same run failed one handoff test: the test's premise was wrong, since `bake e2e 5-site` stops a core it started, so `handoff load` had no running core to refuse. The test now starts the core first (`6b082c6`); no CI run has proved that yet.
- Reviewed by a legate reviewer (Claude Opus 5.6), 2026-12-30: `1beacbc` in full, then the diff to `3f31185`. Verdict: fix first (small), then land once CI passes on the new tip; the findings are answered in `989d5ca`.
