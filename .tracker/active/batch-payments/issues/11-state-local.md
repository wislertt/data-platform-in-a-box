# 11: State store, local backend

Status: ready-for-agent

Blocked by: 03

Size: about 550 lines

Risk: high: deletes data

**Goal:** the platform's state can be pushed, pulled, listed, rolled back and reset on this computer.

**Owns:** `scripts/bakefile/state_store.py`, `scripts/bakefile/mixins/state.py`, `tests/test_state_store.py`, `tests/e2e/test_state.py`.

**Build:**

- The commands, settings and file name in the spec's "Root commands", with a backend interface of save, load, list and delete, and the `local` backend.
- Volumes are carried by the functions in `scripts/bakefile/handoff.py`, called and not copied.
- A push writes to a temporary name, checks that the archive opens, renames it, and only then deletes the oldest. A failed push deletes nothing.
- A pull unpacks and checks the archive before it removes any volume. It refuses while the project has containers.
- Deletes touch only files that match the snapshot name for this environment.

**Port:** `bakelib_next/src/bakelib_next/state_store.py` (316 lines), `bakelib_next/tests/test_state_store.py` (217), `tests/e2e/test_p_state.py` (139), on `origin/backup/p0-foundations`.

**Tests, at which seam:** the store's interface on a temporary folder; one Docker test with the object store only.

**Acceptance:**

- [ ] `uv run pytest tests/test_state_store.py` passes without Docker, with tests that: the fourth push leaves the newest three; a push that fails half way keeps all three; a foreign file in the folder survives `reset`; `rollback` then `pull` gives the older snapshot; the next push after a rollback does not reuse a number still in the folder.
- [ ] `rollback` and `reset` without `--yes` name what they would delete, delete nothing and exit 1.
- [ ] `heavy-run uv run pytest tests/e2e/test_state.py`: push, `bake down --volumes`, pull, and an object written before is back.
- [ ] A corrupt archive fails the pull with the volumes untouched.
- [ ] A reviewer other than the builder signs the delete paths under Comments.

## Comments
