# 02: Shared platform code in platform-kit

Status: ready-for-agent

Blocked by: none

Size: about 500 lines, mostly moves

Risk: low

**Goal:** a second component leaf can use the Compose, image pin and naming code without importing the object store. No behaviour changes.

**Owns:** `data-platform/undercurrents/platform/platform-kit/**`, `data-platform/undercurrents/platform/object-store/**`, `data-platform/consumer/site/bakefile.py`, `data-platform/producer/1-ingestion/batch-ingest/{pyproject.toml,uv.lock,tests/**}`, root `bakefile.py`, `pyproject.toml` (dependencies and sources), `uv.lock`, `scripts/bakefile/{locations,stages}.py`, `tests/test_env.py`.

**Build:**

- Leaf `platform-kit`, made with `bake leaf new`, holding from `object_store`: project naming and the Compose command (`compose.py`), pins and the Compose image guard (`images.py`), names and `platform.yaml` (`naming.py`).
- `Compose` takes a project, a Compose file and an env file. What only the store needs (its root user, S3 address, console) stays in `object_store`.
- `write_env` and `load_images` take the leaf's pin file, so each leaf has its own.
- One helper for "is this service running in this project", replacing `store_running`.
- Every importer changes to the new package. No re-exports stay behind.

**Port:** nothing. The code is on `autopilot`.

**Tests, at which seam:** the existing unit tests move with their module. The object store's Docker tests stay and prove that nothing changed.

**Acceptance:**

- [ ] `bake lint`, `bake test` and `heavy-run bake foreach test` pass.
- [ ] `heavy-run uv run pytest tests/e2e` passes with its tests unchanged.
- [ ] `git grep -nE "from object_store\.(naming|images|compose)" -- '*.py'` finds only store-specific names inside the object store leaf.

## Comments
