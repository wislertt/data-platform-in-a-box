# Bake in this repo

How this repo extends bake (the `bakefile` package: the `bake` CLI and the `bakelib` library), for the facts its source does not show at a glance.

## Where the source is

- The locked version is the `bakefile` entry in `uv.lock`. Its source is in the root `.venv`: `.venv/lib/python3.15/site-packages/bake/` (the CLI, `command`, `console`, `Bakebook`) and `.../bakelib/` (the Spaces and bakebooks the root and the leaves inherit).
- Import `command`, `console`, `spawn_env` and `strip_ansi` from `bake`, not `bakelib`.
- Bitwarden secrets support is `FnoxSpace` in `bakelib/spaces/misc/fnox.py`.

## Where this repo's bake code is

- The root `bakefile.py` holds the bakebook class, its settings, the leaf lists and short commands. Longer code is in `scripts/bakefile/`: `bake e2e` and its stages in `stages.py`, the files of `bake leaf new` in `leaf_scaffold.py`, the test, lint and CI steps in `mixins/checks.py`.
- Import `scripts.bakefile` modules at the top of `bakefile.py`: bake takes the repo's folder off the import path once the file is loaded. No module there imports `bakefile.py`.

## Commands

- `@command(group_name="handoff", name="save")` makes `bake handoff save`.
- A bakebook field reads the env var of the same name, upper-cased (pydantic settings): `compose_project_name` reads `COMPOSE_PROJECT_NAME`, with no parsing code.
- A command fails cleanly with `console.error(..., markup=False)` then `raise typer.Exit(1)`. A raised exception prints a full traceback.
- `bake -n <command>` prints the commands it would run without running them, the cheapest check of what a command does without Docker. `bake -n handoff save` and `bake -n handoff load` do need Docker running: they list the project's volumes to name them.

## Leaves

- `bake leaf new data-platform/<group>/<name> --description ...` creates a Python leaf and prints the steps left by hand.
- The root lists every leaf in `CORE_LEAVES` or `JOB_LEAVES` in `bakefile.py`; `root_bakebook()` passes them to `MetaBakebook` as `sub_bakebooks`, at construction, because class attributes fail ruff `RUF012` and pydantic.
- The root's `_before_foreach` hook runs `uv sync` in a leaf with no `.venv`, since bake's own first-use sync cannot import the leaf's package in the same process. `_run_leaf` does the same for a single leaf.
- `bake foreach update` updates the project dependencies of each Python leaf but `data-platform/generation/payments-service` and `data-platform/undercurrents/orchestration`: raise their packages and images by hand. `data-platform/consumer/site` has no `update` command: raise its npm packages and its `images.yaml` by hand.
- A leaf with no `pyproject.toml` (`data-platform/consumer/site`) runs in the root's environment, so root `ruff`, `ty` and `deptry` check it.

## Managed files

- A file headed `managed by bakefile` is written by bake. `bake mc view <path>` shows the blocks you may edit; bake refuses a change anywhere else. `docs/agents/steering.md` › Maintenance rules gives the order for fixing a wrong managed line.
- This repo's own jobs in `ci.yml` and `cd.yml` come from `_get_zerv_flow_jobs()` in `scripts/bakefile/mixins/zerv_flow.py`, not from the editable blocks. Edit a job there, then run `bake mc sync`. The zerv version a job calls stays an editable pin in the workflow file.
- After a hand edit to an editable block, `bake lint` rewrites its hash in `bake.lock` and passes; commit `bake.lock` with the edit.

## Lint

- `bake lint` runs `ruff format` and `ruff check --fix` as fixers that exit non-zero when they change a file, so the first run after an edit can fail on a fix alone. Run it again: the second run checks the fixed files.
