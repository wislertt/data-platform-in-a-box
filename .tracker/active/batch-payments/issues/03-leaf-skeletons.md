# 03: New leaves, config and command slots

Status: resolved

Blocked by: 02

Size: about 550 lines without lock files

Risk: low

**Goal:** after this ticket each lane works only in its own folder, because every shared file already has the lane's slot.

**Owns:** root `bakefile.py`, `pyproject.toml`, `uv.lock`, `scripts/bakefile/{locations,stages}.py`, new `scripts/bakefile/mixins/{query,measure,state}.py`, `platform.yaml` and `naming.py` in platform-kit, the first version of the leaves `postgres`, `polaris`, `trino`, `payments-service` and `dbt`, `.gitignore`, `README.md` (repo name only), `tests/e2e/test_chain.py` (base path only), `tests/test_env.py`.

**Build:**

- The five leaves in the spec's folder table, each with a bakefile whose `lint` and `test` pass and whose service commands do nothing yet. `postgres` and `polaris` have `up` and `down`. The dbt leaf pins the three dbt packages on Python 3.14 and depends on no other leaf.
- `CORE_LEAVES` is object store, postgres, polaris, in that order. The others join `JOB_LEAVES`.
- `bake e2e` starts the core when any core service is down. A leaf whose service does not exist yet counts as up, so the chain keeps working while lanes build.
- `platform.yaml` gets the buckets, catalog, namespaces and principals of the spec. `bake up` then creates all seven buckets.
- One empty mixin class per command group, already in the root bakebook, so lanes fill `query.py`, `measure.py` and `state.py` and never touch `bakefile.py`. Settings of the spec's "Root commands" are declared here.
- `platform_kit.compose.Compose.address` merges its `env` over `os.environ`, with a test: today `env` replaces the whole environment, so a leaf passing only its password loses `PATH`. This one file of platform-kit is yours too.

**Port:** `undercurrents/platform/core/config.py` (principals) from `origin/backup/p0-foundations`.

**Tests, at which seam:** unit tests on config loading (an unknown namespace in a grant is refused) and on the core order. The e2e test proves the chain still runs.

**Acceptance:**

- [x] `bake foreach lint` and `heavy-run bake foreach test` list and pass all nine leaves.
- [x] `heavy-run uv run pytest tests/e2e` passes.
- [x] `bake up` twice: the second run creates no bucket. `bake down` stops it.
- [x] `wc -l bakefile.py` is at most 300.
- [x] `git grep -n e2e-data-platform-in-a-box -- bakefile.py pyproject.toml uv.lock README.md tests` finds nothing.

## Comments

- 2026-12-30, implement run. All boxes passed on this branch. Outside "Owns": `bake lint` rewrote the `.gitignore` hash in `bake.lock`; the new tests sit in platform-kit's `test_bucket_names.py` and `test_compose.py`.
    - The `trino` leaf's project is `trino-engine` (package `trino_engine`), since a project named `trino` cannot depend on the `trino` client of ticket 07. The folder stays `trino`.
    - The "Root commands" settings live in `ChainSettings` (`stages.py`) and `StateMixin`. A lane's mixin can declare the root helpers it calls (`_project`, `_run_leaf`, `down`) under `if TYPE_CHECKING:`.
- 2026-12-30, review fixes. `bakefile.py` is at 253 of 300 lines: `bake e2e` moved into `ChainSettings` in `stages.py`, which tickets 19 and 20 own.
    - `bake e2e` stops only what was down before it started, also when `bake up` fails. When any service of the project was already running, it calls the own `down` of each core leaf that was down. That does not stop a service a stage starts, such as Trino: ticket 19's stage stops it itself.
