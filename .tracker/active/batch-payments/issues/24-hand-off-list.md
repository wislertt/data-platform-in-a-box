# 24: Hand-off list for the owner

Status: ready-for-agent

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

- [ ] Every command was checked with its `--help` or a dry run. None of the owner's steps was carried out.
- [ ] Every "Owner decides" item and every parked question appears: compared by the second agent against the spec and all Comments.
- [ ] Every link and path in it opens.
- [ ] No secret's value is in it.

## Comments
