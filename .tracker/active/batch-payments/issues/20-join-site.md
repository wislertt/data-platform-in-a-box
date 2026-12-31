# 20: Join: the payments page, and hello removed

Status: ready-for-agent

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

- [ ] `uv run pytest tests/acceptance/test_no_hello.py` passes.
- [ ] `heavy-run uv run pytest tests/e2e/test_chain.py` and `heavy-run uv run pytest tests/e2e/test_handoff.py` pass.
- [ ] `heavy-run uv run pytest tests/acceptance/test_four_days.py` passes if ticket 11 is resolved. Otherwise ticket 21 runs it.
- [ ] `bake lint`, `bake test` and `heavy-run bake foreach test` pass.

## Comments

- 2026-12-30, from ticket 18's review: a missing export fails the build, and `export-payments`' four flags stay.
- 2026-12-30, from ticket 18's review: `build` still reads with the root key, so switch it to the profile `sa-site`.
- 2026-12-30, from ticket 18's review: stop Trino even when `export` fails.
- 2026-12-30, from ticket 18's review: `test_payments_chain.py` must change, since its fixture runs `bake e2e`, which will then create and export the mart itself.
- 2026-12-30, from ticket 10: `bake measure` counts only containers with Compose labels. Give the `docker run` of the site's Node jobs `--label com.docker.compose.project=<project>`, `--label com.docker.compose.service=site` and `--label com.docker.compose.oneoff=True`.
