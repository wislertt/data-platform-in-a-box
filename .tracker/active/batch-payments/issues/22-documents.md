# 22: Documents say what is built

Status: ready-for-agent

Blocked by: 21

Size: about 400 lines of prose

Risk: low

**Goal:** the repo's documents describe this milestone as built, and nothing planned reads as existing.

**Owns:** `docs/reference/{architecture,roadmap,bake}.md`, `README.md`, `AGENTS.md`, `.tracker/backlog/platform-plan/**`.

**Build:**

- The edits in the spec's "Documents this changes", read against the code and every ticket's Comments, not against the spec alone.
- In `architecture.md`, any old repo name or page address still there becomes `data-platform-in-a-box`. The topic name and the word "payments" are already right.
- Seeds `05` to `09`, `11` and `14` in `p0/prs/` are deleted once nothing in them is lost. A leftover worth keeping moves to `notes.md`.
- ADRs and `CONTRIBUTING.md` stay as they are. They are on the owner's list.
- In `architecture.md`, from ticket 02's review: Layout lists `platform-kit`; the root reads `project_network` from `platform_kit`, not `object_store`; `JOB_LEAVES` also holds libraries.

**Port:** nothing.

**Tests, at which seam:** the repo's lint, and a reader who follows the README.

**Acceptance:**

- [ ] `bake lint` passes.
- [ ] `git grep -niE "transactions\.v1|raw\.hello|e2e-data-platform-in-a-box" -- docs/reference README.md AGENTS.md` finds nothing.
- [ ] Every command in the README and `bake.md` that this milestone added was run as written, once.
- [ ] Every path the changed documents name exists, or is marked as planned.
- [ ] `git diff --stat` shows no file under `docs/adr/` and no `CONTRIBUTING.md`.

## Comments
