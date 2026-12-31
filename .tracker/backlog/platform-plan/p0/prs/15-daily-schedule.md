# 15: Daily schedule

Status: needs-triage

Blocked by: none (it waited for 11, whose `bake state` commands the batch payments milestone built)

**Goal:** `p` advances one logical date every day on its own.

**Demo:** A manual dispatch of the daily schedule runs `p`'s next logical date on the payments chain and publishes the site.

**Includes:**

- A daily schedule in `cd.yml` running `p`'s next logical date on `main`'s code.
- `p`'s job in CI pulls its state, runs the logical date and pushes the state back, with the `github-release` backend. No workflow does this yet.
- A missed logical date is caught up one day at a time.

**Leaves out:** the P0 milestone squash to `main` (PR 17).

**Acceptance:**

- [ ] The daily schedule runs on `main`'s code only and advances `p` by one logical date.
- [ ] Two `p` runs on consecutive logical dates show both days on the root site.
- [ ] The `state` release keeps exactly the last 3 snapshots.
- [ ] The flow is proven with a start by hand before the clock starts it.

**To grill:**

- Public snapshot: anyone can download `p`'s state from a public release. It holds generated payments, the ECB's public rates and local-only logins. Recommended: accept after a look inside one snapshot, and never put real data or a real password in `p`.
- Cap blocked cards first: payments declined as `card_blocked` grow from 1.8% of a day at day 30 to 8% at day 90 and 26% at day 365 (simulator seed 42). Recommended: cap, before the schedule starts. It changes the simulated rows and the test data.

**Before building:**

- Try `STATE_BACKEND=github-release` on a private scratch repo: it has run only against a fake `gh`. Check that immutable releases are off, a draft `state` release is refused, a push and pull round-trips, of two uploads of `bake-state.lock` only one succeeds, and a held lock refuses a push.
- Fix [land-ecb before publication](../../../land-ecb-before-publication.md) first.

**The schedule needs:** a start by hand; an Actions `concurrency` group (the lock fails a second job, it does not wait); `contents: write`, also to pull; missed days caught up one at a time. `gh workflow run cd --ref main` today redeploys all three environments from empty data.

**Undo:** `bake state rollback --yes` with `ENV=p` deletes one bad day's snapshot. `gh workflow disable` stops the schedule, and releases too if it lives in `cd`. A killed job leaves `bake-state.lock`; the next error prints how to free it.

**Size:** 57 MB at day 30, about 1.3 MB more a day, against GitHub's 2 GiB per file.
