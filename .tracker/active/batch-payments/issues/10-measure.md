# 10: bake measure and the first memory proof

Status: ready-for-agent

Blocked by: 08, 09

Size: about 550 lines

Risk: medium: may force a stage split

**Goal:** a stage's peak memory is a number a command prints, and the real chain is shown to fit before the lanes join.

**Owns:** `scripts/bakefile/measure.py`, `scripts/bakefile/mixins/measure.py`, `tests/test_measure.py`, `tests/e2e/test_measure.py`, `research/memory.md` in this spec's folder.

**Build:**

- `bake measure` as in the spec. The peak is the highest sum over containers at one sample, not the sum of each container's peak.
- The proof: the core up, 30 days of 1,000 payments landed by `land-oltp` from tables filled with SQL, then Trino and ticket 08's toy project, all under the sampler. It calls the module directly, since `2-batch` does not have these steps yet.
- `research/memory.md`: peak per container, total peak, seconds, the Docker memory limit and the machine.

**Port:** `undercurrents/platform/core/measure.py` (246 lines), `tests/test_measure.py` (234), `tests/e2e/test_measure.py` (57), on `origin/backup/p0-foundations`.

**Tests, at which seam:** a fake `docker stats` probe for the arithmetic, one real run for the command.

**Acceptance:**

- [ ] `uv run pytest tests/test_measure.py` passes without Docker, with tests that: two containers that peak at different times are not added up; over budget exits 1 and still writes the file; a failing stage exits with the stage's error.
- [ ] `heavy-run bake measure 5-site --logical-date 2026-01-01 --out FILE` writes every field of the spec.
- [ ] `heavy-run bake measure 5-site --logical-date 2026-01-01 --out FILE --budget-bytes 1` exits 1.
- [ ] The proof's total is under 7,000,000,000 bytes and recorded. If it is over, lower the heap limits first. If that is not enough, write the numbers and the split you recommend under Comments, and set `Status: needs-info`.
- [ ] The file says that samples come about every 2 seconds, so a shorter peak can be missed.

## Comments
