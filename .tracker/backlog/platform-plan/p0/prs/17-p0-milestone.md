# 17: P0 milestone

Status: needs-triage

Blocked by: 12, 13, 15

**Goal:** P0 reaches `main` with the payments chain.

**Demo:** `develop` squash-merges into `main` as `v0.1.0`; the push deploys `d`, `n` and `p`, and the next daily run advances `p`.

**Includes:**

- The P0 milestone: `develop` squash-merges into `main` (first real release `v0.1.0`), is deleted and recreated from `main`.

**Decided:**

- No earlier, smaller `v0.1.0` milestone: the P0 plan stays as written (2026-12-23).

**Acceptance:**

- [ ] The cut line holds: the payments page deployed to `d`, `n` and `p` from a staged run with state carried between two runs.
- [ ] The daily schedule runs from `main` and advances `p` by one logical date.
