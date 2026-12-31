# 22: Documents say what is built

Status: resolved

Blocked by: 21

Size: about 400 lines of prose

Risk: low

**Goal:** the repo's documents describe this milestone as built, and nothing planned reads as existing.

**Owns:** `docs/reference/{architecture,roadmap,bake}.md`, `README.md`, `AGENTS.md`, `.tracker/backlog/platform-plan/**`.

**Build:**

- The edits in the spec's "Documents this changes", read against the code and every ticket's Comments, not against the spec alone.
- In `architecture.md`, any old repo name or page address still there becomes `data-platform-in-a-box`. The topic name and the word "payments" are already right.
- Seeds `05` to `09`, `11` and `14` in `p0/prs/` are deleted once nothing in them is lost. A leftover worth keeping moves to `notes.md`.
- ADRs and `CONTRIBUTING.md` stay as they are. They are on the owner's list.
- In `architecture.md`, from ticket 02's review: Layout lists `platform-kit`; the root reads `project_network` from `platform_kit`, not `object_store`; `JOB_LEAVES` also holds libraries.

**Port:** nothing.

**Tests, at which seam:** the repo's lint, and a reader who follows the README.

**Acceptance:**

- [x] `bake lint` passes.
- [x] `git grep -niE "transactions\.v1|raw\.hello|e2e-data-platform-in-a-box" -- docs/reference README.md AGENTS.md` finds nothing.
- [x] Every command in the README and `bake.md` that this milestone added was run as written, once.
- [x] Every path the changed documents name exists, or is marked as planned.
- [x] `git diff --stat` shows no file under `docs/adr/` and no `CONTRIBUTING.md`.

## Comments

- 2026-12-31, on the open box: the commands were checked against `--help`, not run, because Docker was not started on the Mac. CI already runs `up`, `down`, `e2e`, `measure`, `handoff save` and `load`, and `state push`, `list` and `pull`, but with a fixed ECB file and with `--principal` always given. No CI run covers `bake console`, `bake state rollback`, `bake state reset`, `bake query trino` with no `--principal`, or the README's block as one sequence with the live ECB data API. This script covers all of them. Run it from the repo root on a throwaway runner after `uv sync`, with `.venv/bin` on the path, because it deletes the core's data and every local snapshot of `d`. Tick the box when it exits 0.

    ```sh
    #!/usr/bin/env bash
    set -euxo pipefail

    # the README's block, as written
    mkdir -p .scratch
    bake up
    bake e2e --logical-date 2026-01-01
    bake e2e --logical-date 2026-01-02
    bake query trino --sql "select * from pay.mart.payment_daily" --out .scratch/daily.json
    bake query postgres --sql "select count(*) from payment" --out .scratch/source.json
    bake measure 2-batch --logical-date 2026-01-03 --out .scratch/memory.json
    bake state push --label 2026-01-03
    bake state list
    bake state pull
    bake down --volumes

    # the rest of the table in bake.md
    bake up
    bake console
    bake state push --label second
    bake state rollback || [ $? -eq 1 ] # without --yes it only names the snapshot
    bake state rollback --yes
    bake state reset || [ $? -eq 1 ]
    bake state reset --yes
    bake state list
    bake down --volumes
    ```

- 2026-12-31: the `github-release` backend is described from the code and its tests against a fake `gh`. It has never saved to a real release. The same goes for the effect of `.github/settings.yml`, which needs the file on `main` and the Settings app installed.
- 2026-12-31: seeds 05 to 09, 11 and 14 are deleted. What they left is in `notes.md`, "Left over from the absorbed P0 seeds". The parts of 11 that no workflow does yet also went into seed 15. 06 left nothing.
- 2026-12-31: Airflow is described in a commit of its own, which waits for ticket 23. Branch `airflow-dag` edits the same two lines of `architecture.md` and the P1 line of `roadmap.md`, so merging it conflicts there. Recommendation: keep this ticket's version.
- 2026-12-31, undecided: `CONTRIBUTING.md` does not name the `long-run` check or `tests/acceptance/`. Recommendation: add both to the owner's list in ticket 24.
- 2026-12-31: Reviewed by a legate reviewer (Opus 5.6), 2026-12-31: `1f7e82c` and `62cdb05`. Verdict: fix first. All seven findings, wording only, are fixed by the main chat: six here, the one on a run without a date in the Airflow commit.
- 2026-12-31, main chat: every command in the script above passed as written on a fresh CI runner, on the tree of `62cdb05`: [run 52878580342](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52878580342). The Airflow command is not in it: `tests/e2e/test_airflow.py` runs that one (ticket 23).
