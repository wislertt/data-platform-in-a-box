# 17: P0 milestone

Status: needs-triage

Blocked by: 12, 13, 15

**Goal:** P0 reaches `main` with the payments chain.

**Demo:** `develop` squash-merges into `main` as `v0.1.0`; the push deploys `d`, `n` and `p`, and the next daily run advances `p`.

**Includes:**

- The P0 milestone: `develop` squash-merges into `main` (release `v0.1.0`), is deleted and recreated from `main`.

**Decided:**

- No earlier, smaller `v0.1.0` milestone: the P0 plan stays as written (2026-12-23). The batch payments milestone went to `main` as the patch `v0.0.1` (2026-12-31), so `v0.1.0` still marks the end of P0.

**Acceptance:**

- [ ] The cut line holds: the payments page deployed to `d`, `n` and `p` from a staged run with state carried between two runs.
- [ ] The daily schedule runs from `main` and advances `p` by one logical date.
