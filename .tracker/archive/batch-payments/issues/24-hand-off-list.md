# 24: Hand-off list for the owner

Status: resolved

Blocked by: 12, 22, 23 (resolved or wontfix)

Size: about 150 lines of prose

Risk: low

**Goal:** one page with every step only the owner can take after this milestone, each ready to run.

**Owns:** `hand-off.md` in this spec's folder.

**Build:** for each step: what it does, why it waits, the exact command or click, how to check it, how to undo it, and what it needs first. In order:

1. Read the result: the page of `d`, and one local run.
2. The "Owner decides" list, each with the exact new text for the ADR or `CONTRIBUTING.md` line, ready to paste.
3. Merge `autopilot` to `develop`, then `develop` to `main`.
4. Release `v0.1.0`.
5. The daily schedule for `p`, and the first real `state` release. `STATE_BACKEND=github-release` has run only against a fake `gh` until then.
6. GitHub settings and the leftover seeds in `p0/prs/`.
7. Public images on GHCR (the image mirror), if still wanted.
8. Questions parked under any ticket's Comments, each with its recommendation.

It also says what was not proven, whether Airflow was dropped, and the measured limits.

**Port:** nothing.

**Tests, at which seam:** a second agent reads the page with no other context and lists what it could not follow. Fix those.

**Acceptance:**

- [x] Every command was checked with its `--help` or a dry run. None of the owner's steps was carried out.
- [x] Every "Owner decides" item and every parked question appears: compared by the second agent against the spec and all Comments.
- [x] Every link and path in it opens.
- [x] No secret's value is in it.

## Comments

- 2026-12-31, builder: wrote `hand-off.md`, on the tree of `eef1f6e` and as if ticket 23 had landed. `bake` and `gh` commands were checked with `--help` or a dry run; no owner step was carried out. Not run: the page's commands that write to GitHub or start Docker. The release title was tested with `@semantic-release/commit-analyzer` on this repo's `.releaserc.mjs`: only a title with `[MINOR]` and no `/` gives a minor release. The growth of `card_blocked` was run with the simulator's own code for 365 days, seed 42. The lines marked `TODO(24)` wait for CI results. The box about the second agent is open. The text for ADR 0004 differs from the spec's: the test that reruns each stage alone on its saved input does not exist yet.
- 2026-12-31: Reviewed by a legate reviewer (Claude Opus 5.6), 2026-12-31: `cb31ea8`. Verdict: fix first. It read the page with no other context, and found every "Owner decides" item and every open parked question it met in the Comments. All eleven findings, wording and commands only, are fixed by the main chat as it proposed; the fixed text was not read again.
- 2026-12-31, main chat: "Every documented command, run once" left the list of what was not proven: ticket 22's script passed in [run 52878580342](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52878580342).
- 2026-12-31, main chat: the lines marked `TODO(24)` are filled from the CI results.
