# 12: State store, github-release backend

Status: ready-for-agent

Blocked by: 11

Size: about 400 lines

Risk: high: deletes remote data

**Goal:** the same commands can keep snapshots as assets of one GitHub release named `state`. It is built and tested here, and first used for real by the owner's daily schedule later.

**Owns:** `scripts/bakefile/state_github.py`, `tests/fake_gh.py`, `tests/test_state_github.py`, `tests/test_state_store.py`, and the backend choice in `scripts/bakefile/state_store.py`.

**Build:** the backend on the `gh` command line, chosen by `STATE_BACKEND=github-release`. It creates the release when missing, uploads, checks the uploaded size, then deletes the oldest asset. An archive of 2 GiB or more is refused before upload, since that is GitHub's limit per file.

- The backend also needs its own `locked()`, which refuses a second command. A folder lock on one computer does not cover two CI jobs.
- A push downloads and checks the newest snapshot first, through the backend's `load`.
- The project comparison uses the Compose project name, which holds a hash of the worktree's path. CI's snapshots therefore need `--any-project` on another computer.
- Before `github-release` reaches a real backend, replace `test_the_github_release_backend_says_it_is_not_built_and_deletes_nothing` in `tests/test_state_store.py`. It runs `bake state reset --yes`, which would then delete the real snapshots.

**Port:** `GitHubReleaseBackend` in `bakelib_next/src/bakelib_next/state_store.py`, `gh.py` (58 lines), and only the `release` part of `bakelib_next/tests/fake_gh.py`, on `origin/backup/p0-foundations`.

**Tests, at which seam:** a fake `gh` first on `PATH`. No test and no builder calls the real GitHub: a real `state` release waits for the owner.

**Acceptance:**

- [ ] `uv run pytest tests/test_state_github.py tests/test_state_store.py` passes. The shared behaviour tests of ticket 11 run on both backends.
- [ ] A failed or short upload deletes no asset.
- [ ] A test makes the fake `gh` fail on any release other than `state`, and all tests pass with it.
- [ ] The default backend is still `local`: a test unsets `STATE_BACKEND`.

## Comments
