# 21: Acceptance tests and the 30-day run in CI

Status: ready-for-agent

Blocked by: 01, 10, 11, 20

Size: about 350 lines

Risk: medium: long runs, fixes spread over leaves

**Goal:** CI decides that the milestone is done, and the guessed limits become measured ones.

**Owns:** `.github/workflows/{e2e,long-run,deploy-env}.yml`, `tests/test_workflows.py`, `research/limits.md` in this spec's folder. A fix in a leaf goes in as its own commit, with a line under Comments.

**Build:**

- `e2e.yml` runs `tests/e2e` and `tests/acceptance` without `long/`, as separate jobs, each under 60 minutes.
- `long-run.yml` runs the 30 days on `ubuntu-24.04-arm` when a pull request changes `tests/acceptance/long/**` or the workflow itself, with a 240-minute limit. It uploads `days.jsonl`.
- The stage jobs in `deploy-env.yml` still run with the new steps and fit their time limit. They use `ECB_SOURCE`'s default, the real API.
- `research/limits.md`: the measured day times, archive sizes and peaks. For each guess in D7, the limit to keep, with about 1.5 times headroom over the measurement. A new limit is a change to `tests/acceptance/`, so a reviewer signs it.

**Port:** the job summary table of `.github/workflows/measure-stages.yml` (70 lines), on `origin/backup/p0-foundations`.

**Tests, at which seam:** GitHub's own checks on the pull request, and `tests/test_workflows.py` for the rules on secrets and permissions.

**Acceptance:**

- [ ] `gh pr checks <PR>` shows every check in D9 green, `long-run` included.
- [ ] D1 to D8 pass in that CI run, each linked under Comments.
- [ ] `git diff <commit of ticket 01> -- tests/acceptance` is empty, or each change has its reviewer's reason under Comments.
- [ ] No limit in D7 is still marked "guess" in the spec.
- [ ] Locally, each acceptance file outside `long/` was run once through `heavy-run`, one at a time. A file over 10 minutes is left to CI, and its time is written down.

## Comments
