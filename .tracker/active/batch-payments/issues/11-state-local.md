# 11: State store, local backend

Status: resolved

Blocked by: 03

Size: about 550 lines

Risk: high: deletes data

**Goal:** the platform's state can be pushed, pulled, listed, rolled back and reset on this computer.

**Owns:** `scripts/bakefile/state_store.py`, `scripts/bakefile/mixins/state.py`, `tests/test_state_store.py`, `tests/fake_docker.py`, `tests/e2e/test_state.py`.

**Build:**

- The commands, settings and file name in the spec's "Root commands", with a backend interface of save, load, list and delete, and the `local` backend.
- Volumes are carried by the functions in `scripts/bakefile/handoff.py`, called and not copied.
- A push writes to a temporary name, checks that the archive opens, renames it, and only then deletes the oldest. A failed push deletes nothing.
- A pull unpacks and checks the archive before it removes any volume. It refuses while the project has containers.
- Deletes touch only files that match the snapshot name for this environment.

**Port:** `bakelib_next/src/bakelib_next/state_store.py` (316 lines), `bakelib_next/tests/test_state_store.py` (217), `tests/e2e/test_p_state.py` (139), on `origin/backup/p0-foundations`.

**Tests, at which seam:** the store's interface on a temporary folder; one Docker test with the object store only.

**Acceptance:**

- [x] `uv run pytest tests/test_state_store.py` passes without Docker, with tests that: the fourth push leaves the newest three; a push that fails half way keeps all three; a foreign file in the folder survives `reset`; `rollback` then `pull` gives the older snapshot; the next push after a rollback does not reuse a number still in the folder.
- [x] `rollback` and `reset` without `--yes` name what they would delete, delete nothing and exit 1.
- [x] `heavy-run uv run pytest tests/e2e/test_state.py`: push, `bake down --volumes`, pull, and an object written before is back.
- [x] A corrupt archive fails the pull with the volumes untouched.
- [x] A reviewer other than the builder signs the delete paths under Comments.

## Comments

- 2026-12-30, implement run. Every box but the reviewer's signature passed on this branch. Each delete guard but the oldest-first order was taken out in turn, and a test failed each time.
    - A push also refuses a project with no volumes. Otherwise three pushes after `bake down --volumes` would delete every good snapshot.
    - `bake -n` with any `bake state` command changes nothing.
    - `state rollback` also deletes the only snapshot left, as the spec says, and the next pull then keeps the volumes it finds.
    - `STATE_BACKEND` takes only `local` or `github-release`. Until ticket 12, `github-release` exits 1 and touches nothing.
- 2026-12-30, fixes after the interrogation and the code review. The reviewer's signature is still open. The oldest-first order has a test now.
    - **Another project's snapshot:** push and pull compare the project in the newest snapshot with their own and refuse when they differ. `--any-project` on either accepts it, to move state between machines. `rollback` and `reset` do not compare, since they delete only with `--yes`.
    - **A corrupt newest snapshot:** push checks it before it stops the core, and refuses until `bake state rollback --yes` deletes it. So a corrupt snapshot never counts towards the three kept while it is the newest.
    - **An unfinished pull:** a load creates the volume `<project>_load-unfinished` before it removes the first volume and deletes it at the end. Push and `handoff save` refuse while it exists. A pull that finishes, or `bake down --volumes`, clears it.
    - **Two commands at once:** the second is refused at once. A lock on the state folder covers push, pull and the two deletes; a lock per Compose project, in `~/.local/state/data-platform-in-a-box/`, covers the volumes and `bake handoff` too. The system frees both when the process ends.
    - **What can be restored:** `read_saved` in `handoff.py` is the one check, for `bake handoff load` and for snapshots. A volume name need not be `<project>_<key>`, since a Compose file may set `name:`. Instead a load refuses a name Docker does not take, two archives for one volume, and an existing volume that is not the project's.
    - **No volumes:** `handoff save` and `handoff load` refuse an empty set. No CI job or test needs one: `deploy-env.yml` and `tests/e2e/test_chain.py` run a stage before each save.
    - `bake clean` and `bake setup-dev` keep `.state` and a `STATE_DIR` inside the repo. `bake clean --all` still deletes them.
- 2026-12-30, signed by a reviewer other than the builder (Opus, `interrogate`). Deletes reviewed at `403a30f`. Unless noted, removing each guard in a copy made a quick test fail.
    - **Snapshots,** `state_store.py:117` (prune :172, rollback and reset :194-200): name pattern, newest 3 kept, oldest first, folder lock, project comparison (push only), `--yes` and dry run (rollback, reset).
    - **Part file,** `state_store.py:88,111`: fixed name; :88 runs under the folder lock. Read only.
    - **Volumes,** `handoff.py:146`: tar and manifest check, foreign and held volume checks, image check, project lock, marker. The running check (:138) rests on `test_a_pull_refuses_while_the_project_has_containers`, on real Docker.
    - **Marker,** `handoff.py:157`: removed last, after a second running check. The proof is the kill runs on fake Docker.
    - `bake clean` and `bake setup-dev` skip `.state` and a `STATE_DIR` inside the repo. `bake clean --all` still deletes `.state`, as documented.
- 2026-12-30, five follow-ups that did not block, fixed right after this ticket, the second one in ticket 12: `down --volumes` during a load removes the marker; pushes after `--any-project` delete the other project's snapshots; a load whose first removal fails leaves whole volumes marked as unfinished; two refusals name no way out; tests leave lock files in the home folder.
- 2026-12-30, follow-ups fixed in `handoff.py`: `bake down --volumes` refuses during a save or load, and fails when a container still holds a volume; the unfinished mark now has no Compose label, and `bake` removes it after a finished load, after `bake down --volumes` deleted every volume, or when a container stops a load at its first removal, before anything changed; the foreign-volume and container-in-use refusals name a way out; quick tests cover the running check; tests lock in a home folder of their own.
