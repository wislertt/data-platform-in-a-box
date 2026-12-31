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

- [x] `uv run pytest tests/test_measure.py` passes without Docker, with tests that: two containers that peak at different times are not added up; over budget exits 1 and still writes the file; a failing stage exits with the stage's error.
- [x] `heavy-run bake measure 5-site --logical-date 2026-01-01 --out FILE` writes every field of the spec.
- [x] `heavy-run bake measure 5-site --logical-date 2026-01-01 --out FILE --budget-bytes 1` exits 1.
- [x] The proof's total is under 7,000,000,000 bytes and recorded. If it is over, lower the heap limits first. If that is not enough, write the numbers and the split you recommend under Comments, and set `Status: needs-info`.
- [x] The file says that samples come about every 2 seconds, so a shorter peak can be missed.

## Comments

- 2026-12-30, builder, part one (the command and its tests; the proof waits for tickets 08 and 09). `bake measure` calls the root's `e2e` in its own process rather than starting a second `bake`: a parent `bake` that gets Ctrl-C can kill its child before the child stops its containers. A failed stage writes no file. A run that sampled no container exits 1, so an empty measurement never passes the budget. A sample Docker fails to give is warned about, and the rest count.
- The `5-site` number is incomplete until ticket 20: the site's Node jobs start with `docker run` on the project's network, without Compose labels, so they are not counted. Ticket 20 adds the labels.
- 2026-12-30, review fixes: lost samples could make the peak read low. `measure()` now fails when a stage ran over 15 s without a good sample (a healthy `docker stats` takes 2 s and a call is cut at 8 s, so one hung call passes and two in a row fail), and the JSON holds `longest_gap_seconds`. That changed the spec's "Root commands" contract.
- 2026-12-30, reviewer (Claude Opus 5.6), second look at 6b2a8af..986198b, by reading only: land part one. Real-Docker acceptance runs not checked by the reviewer.
- 2026-12-30, builder, part two: the proof is `research/memory_proof.py` in this spec's folder, kept beside the numbers so they can be taken again. It measures each step by itself (core up, 30 `land-oltp` days, Trino and the toy project, queries over the 30 days), so one bad step does not lose the rest, and adds a 31st day landed while Trino runs.
- 2026-12-30: boxes 2 and 3 are ticked on CI, not under `heavy-run`: `tests/e2e/test_measure.py::test_a_real_stage_is_measured_and_held_to_its_budget` passed (not skipped; `test_ctrl_c_leaves_no_container` passed too) in the `e2e` job of [run 52718056510](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52718056510), on ubuntu-24.04-arm, on a commit with the tree of `5f096e4`.
- 2026-12-31, builder: `research/memory.md` holds the CI numbers of one logical date (run 52718653671). Box 4 stays open: the proof is 30 days, and `research/memory_proof.py` has not run on Docker. Question: do the CI numbers of the real chain replace the 30-day proof? Recommendation: no, run the proof once on CI, because one day does not show what 30 days of history cost Trino.
- 2026-12-31, builder: box 4 is ticked on [run 52873954175](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52873954175), the 30-day proof: all 40 steps passed, highest total 2,226,514,821 bytes. The question above is answered, both sets of numbers are in `research/memory.md`. The run did not check for OOM kills.
