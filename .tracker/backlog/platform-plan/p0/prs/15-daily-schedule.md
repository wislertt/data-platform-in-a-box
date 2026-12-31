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
- [ ] The flow is proven with a manual dispatch on `develop` before the milestone.

**To grill:**

- `main` holds only the initial commit's README until the milestone, so the schedule has nothing to run before PR 17, the first milestone; whether it stays off until then.
