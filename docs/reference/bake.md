# Bake in this repo

How this repo extends bake (the `bakefile` package: the `bake` CLI and the `bakelib` library), for the facts its source does not show at a glance.

## Where the source is

- The locked version is the `bakefile` entry in `uv.lock`. Its source is in the root `.venv`: `.venv/lib/python3.15/site-packages/bake/` (the CLI, `command`, `console`, `Bakebook`) and `.../bakelib/` (the Spaces and bakebooks the root and the leaves inherit).
- Import `command`, `console`, `spawn_env` and `strip_ansi` from `bake`, not `bakelib`.
- Bitwarden secrets support is `FnoxSpace` in `bakelib/spaces/misc/fnox.py`.

## Where this repo's bake code is

- The root `bakefile.py` holds the bakebook class, its settings, the leaf lists and short commands. Longer code is in `scripts/bakefile/`:
    - `stages.py`: `bake e2e` and its stages.
    - `mixins/`: the command groups the root class inherits. `query.py`, `measure.py` and `state.py` hold the commands of those names, `checks.py` the test, lint and CI steps, `zerv_flow.py` this repo's CI jobs.
    - `query_postgres.py`, `measure.py`, `state_store.py` and `state_github.py`: the code behind those commands. `state_github.py` is the `github-release` backend.
    - `handoff.py` and `pages.py`: `bake handoff` and `bake publish-site`.
    - `leaf_scaffold.py`: the files of `bake leaf new`.
    - `locations.py`: the path of every leaf. `images.py` and `errors.py` are shared helpers.
- Import `scripts.bakefile` modules at the top of `bakefile.py`: bake takes the repo's folder off the import path once the file is loaded. No module there imports `bakefile.py`.

## Commands

- `bake <command> --help` gives every option. The root's commands for the platform:

    | Command                                                      | Does                                                                                                |
    | ------------------------------------------------------------ | --------------------------------------------------------------------------------------------------- |
    | `bake up`, `bake down [--volumes]`                           | start and stop the core; `--volumes` also deletes its data                                          |
    | `bake e2e [STAGE] --logical-date D`                          | run every stage, or one, for a logical date                                                         |
    | `bake query trino --sql SQL --out FILE [--principal NAME]`   | run SQL on the Iceberg tables; starts Trino when it is down                                         |
    | `bake query postgres --sql SQL --out FILE`                   | run SQL on the source database `payments`                                                           |
    | `bake measure STAGE --logical-date D --out FILE`             | run a stage and write its peak memory; `--budget-bytes` sets the limit                              |
    | `bake state push --label L`, `bake state pull`               | save the core's volumes as a snapshot, and put the newest one back                                  |
    | `bake state list`, `bake state rollback`, `bake state reset` | name the snapshots, delete the newest, delete all of `ENV`'s; the last two delete only with `--yes` |
    | `bake handoff save --to DIR`, `bake handoff load --from DIR` | carry the volumes from one CI job to the next                                                       |
    | `bake console`                                               | print the object store console's URL and login                                                      |

- When a step of `2-batch` fails for a date, `bake e2e` refuses the next date and names the one to run again.
- A local platform from before `simulated_day` had the column `finished` needs its volumes removed once: `bake down --volumes`.
- `bake e2e 2-batch --logical-date D --orchestrator airflow` runs that stage's steps as an Airflow DAG. The default is `bake`.
- `bake query` and `bake measure` write to `--out`, whose folder must exist. `bake query` needs the core up. `bake state pull` refuses to run while the core is up.
- Settings are environment variables:
    - `SIMULATOR_SEED`: the seed of the simulated rows, 42 by default.
    - `ECB_SOURCE`: a CSV file or another series URL to read the ECB rates from. Empty means the ECB data API.
    - `STATE_BACKEND`: `local` (the default) or `github-release`. `STATE_DIR` is the folder of the local one.
    - `IMAGE_REGISTRY`: a registry to pull images from instead of the upstream ones.
    - `COMPOSE_PROJECT_NAME`: the Compose project, when the worktree's own name does not fit.
- `@command(group_name="handoff", name="save")` makes `bake handoff save`.
- A bakebook field reads the env var of the same name, upper-cased (pydantic settings): `compose_project_name` reads `COMPOSE_PROJECT_NAME`, with no parsing code.
- A command fails cleanly with `console.error(..., markup=False)` then `raise typer.Exit(1)`. A raised exception prints a full traceback.
- `bake -n <command>` prints the commands it would run without running them, the cheapest check of what a command does without Docker. `bake -n handoff save` and `bake -n handoff load` do need Docker running: they list the project's volumes to name them.

## Leaves

- `bake leaf new data-platform/<group>/<name> --description ...` creates a Python leaf and prints the steps left by hand.
- The root lists every leaf in `CORE_LEAVES` or `JOB_LEAVES` in `bakefile.py`; `root_bakebook()` passes them to `MetaBakebook` as `sub_bakebooks`, at construction, because class attributes fail ruff `RUF012` and pydantic.
- The root's `_before_foreach` hook runs `uv sync` in a leaf with no `.venv`, since bake's own first-use sync cannot import the leaf's package in the same process. `_run_leaf` does the same for a single leaf.
- `bake foreach update` updates the project dependencies of each Python leaf. It leaves out three leaves, whose versions you raise by hand:
    - `data-platform/consumer/site`: its npm packages and `images.yaml`.
    - `data-platform/generation/payments-service`: its Go modules and `images.yaml`.
    - The orchestration leaf: Airflow in its `pyproject.toml`.
- A leaf with no `pyproject.toml` (the site and the payments service) runs in the root's environment, so root `ruff`, `ty` and `deptry` check it.
- `data-platform/producer/2-transformation/dbt` and the orchestration leaf run on Python 3.14, set in their `.python-version`. The root runs on 3.15.

## Managed files

- A file headed `managed by bakefile` is written by bake. `bake mc view <path>` shows the blocks you may edit; bake refuses a change anywhere else. `docs/agents/steering.md` › Maintenance rules gives the order for fixing a wrong managed line.
- This repo's own jobs in `ci.yml` and `cd.yml` come from `_get_zerv_flow_jobs()` in `scripts/bakefile/mixins/zerv_flow.py`, not from the editable blocks. Edit a job there, then run `bake mc sync`. The zerv version a job calls stays an editable pin in the workflow file.
- After a hand edit to an editable block, `bake lint` rewrites its hash in `bake.lock` and passes; commit `bake.lock` with the edit.

## Lint

- `bake lint` runs `ruff format` and `ruff check --fix` as fixers that exit non-zero when they change a file, so the first run after an edit can fail on a fix alone. Run it again: the second run checks the fixed files.
