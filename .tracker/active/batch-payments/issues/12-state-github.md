# 12: State store, github-release backend

Status: resolved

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

- [x] `uv run pytest tests/test_state_github.py tests/test_state_store.py` passes. The shared behaviour tests of ticket 11 run on both backends.
- [x] A failed or short upload deletes no asset.
- [x] A test makes the fake `gh` fail on any release other than `state`, and all tests pass with it.
- [x] The default backend is still `local`: a test unsets `STATE_BACKEND`.

## Comments

- 2026-12-30, implement run. The backend is built on the fake `gh` only, and nothing was written to the real GitHub. Each guard on the save and delete paths was taken out in turn, and a test failed each time.
    - **Delete paths.** Every delete names one asset by its id.
        - A push deletes old snapshots only after GitHub reports the new one with its size and, when GitHub gives one, its SHA-256. It prints `saved` first.
        - `rollback` and `reset` need `--yes` and match only snapshot names of this environment. Under the lock they compare the snapshots with the ones listed before it, and delete nothing when these differ.
        - A failed upload deletes only what that same upload left. Each upload has a label of its own, and the label must match. A snapshot of another upload stays, and the command says so.
        - GitHub can carry out a delete and still answer with an error. After a failed delete the backend reads the release again and counts the delete as done only when a successful read lacks the id. When that read fails too, the error names the snapshot that may be gone.
    - **The lock.** It is a small asset, `bake-state.lock`, in the release. GitHub takes a name only once, so the lock covers two computers and two CI jobs. One lock covers every environment. A command that finds it is refused.
    - **A killed command leaves its lock.** Later commands stop until somebody frees it. The error says to check first that no job still runs, then prints the command that frees this one lock by its id. Freeing it by age could let two commands run at once, so nothing does that.
    - **The daily schedule needs an Actions `concurrency` group too.** The group makes a second job wait instead of fail. It does not replace the lock, since it does not cover a laptop. A cancelled job can be killed before it frees the lock, so somebody may still have to free it.
    - **A lock freed by hand while its command still runs.** That command stops at its next read, save or delete, because it finds its lock gone. If it is already past that check, the change it started still runs. For a delete this is one request. For a save it is the whole upload, up to 2 GiB. A second command can start in that time and find an unfinished upload, and a `rollback` would then delete it. A second push cannot replace a snapshot, since GitHub refuses a name it has. Two pushes could delete one old snapshot more than either planned.
    - `pull` takes the lock too, so a CI job needs `contents: write` to pull. The first `pull` creates the release.
    - The backend needs `GITHUB_REPOSITORY=owner/name`, which GitHub Actions sets. Without it, the command exits 1. The error does not repeat the value, since it can hold a token.
    - The backend refuses an empty `ENV`, which would otherwise mean `d`. The `local` backend still takes it as `d`.
    - Both backends refuse a label that holds two dots in a row or ends in a dot, since GitHub renames such a file. The refusal comes before the core stops, in a dry run too.
    - **A draft release named `state`.** GitHub's docs say that a read by tag returns a published release, so a draft answers 404. The backend then reads the list of releases, and refuses when a draft is there. The docs also say that only a user with push access gets drafts in that list. With a read-only token, `bake state list` and a dry run can therefore still report no state.
    - **After `--any-project`, later pushes delete the other project's snapshots.** The refusal and the option's help say so. For the `local` backend the refusal advises a `STATE_DIR` per project. `rollback` and `reset` without `--yes` name each snapshot's project on the `local` backend only, since GitHub needs a download for it.
    - **Two tests that failed once.** Two test runs at the same time shared the lock per Compose project in the home folder, so one refused the other. Holding that lock by hand gave the same two failures. Each fake Docker now has a home folder of its own, and a test waits for the pause as long as its command runs.
    - **Outside "Owns".**
        - `StateError` moved from `state_store.py` to `scripts/bakefile/errors.py`. Both backends raise it, and `state_store.py` imports `state_github.py`, so leaving it there makes a circular import.
        - `scripts/bakefile/mixins/state.py` passes the listed snapshots to `rollback` and `reset`, prints `saved` before the deletes, and names the project.
        - `tests/fake_docker.py` has the change for the two tests.
- 2026-12-30, questions.
    - The repo is public, so anyone could download a snapshot, with the Postgres data in it. My recommendation is to confirm, before the first real push, that a snapshot holds only generated data and the throwaway secrets. The backend keeps snapshots in the release, as ADR 0003 decides.
    - `rollback` and `reset` do not compare the Compose project, and one release serves all projects. My recommendation is to keep this, since a rollback must also work on a snapshot that cannot be read.
- 2026-12-30, not checked against the real GitHub. The fake assumes each of these:
    - An upload that broke off keeps its label and its name.
    - Two uploads of one name at the same moment cannot both pass. If both do, every later command refuses the repeated name.
    - An asset shows in the release at once after its upload, and is missing at once after its delete.
    - A draft shows in the list of releases for a token with push access.

    For the owner's first try, on a scratch repo of yours named in `R`:

    ```sh
    export GITHUB_REPOSITORY="$R" STATE_BACKEND=github-release ENV=d
    gh release create state --draft --title state --notes x --repo "$R"
    bake state list                 # must be refused: the release is a draft
    gh release delete state --repo "$R" --yes
    bake up
    bake state push --label try-1
    gh api "repos/$R/releases/tags/state" --jq '.assets[] | [.name, .label, .state, .size, .digest]'
    bake state pull
    bake state list
    echo x > /tmp/bake-state.lock
    gh release upload state "/tmp/bake-state.lock#one" --repo "$R" & gh release upload state "/tmp/bake-state.lock#two" --repo "$R"; wait
    bake state push --label try-2   # must be refused: the lock is held; run the command it prints
    bake state reset --yes
    ```

    Exactly one of the two uploads must succeed. Release immutability must be off in that repo.

- 2026-12-30, second review, by a reviewer other than the builder: signed for landing at `6fea67d`. Read every delete path (push pruning, `rollback`, `reset`, failed-upload cleanup, lock release) in `state_github.py`, `state_store.py` and `mixins/state.py`, and checked each point of both reviews. Ran `tests/test_state_github.py` (72 passed) and `tests/test_state_store.py` (122 passed) at `4b11ccc`, which has the same files, plus six fault probes on the fake `gh`. Not checked against the real GitHub. Four low findings stay open.
- 2026-12-30, follow-up: the four low findings of the second review are fixed, each with a test in `tests/test_state_github.py`.
- Reviewed by a legate reviewer (Claude Opus 5.6), 2026-12-31: origin/autopilot (`e79667d`)..`374e549`, the messages of a failed or interrupted delete. Verdict: signed for landing, two low findings, neither blocking; not checked against the real GitHub. The two: Ctrl-C right after a finished delete can leave that one unreported, and a closed stdout stops the remaining deletes. `bake state list` shows the truth in both cases.
