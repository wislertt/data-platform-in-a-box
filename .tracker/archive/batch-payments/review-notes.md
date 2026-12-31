# Review notes: batch payments

The owner's review of the pull request from `autopilot` to `develop`. Notes are collected here first and fixed together, since each push to the pull request restarted the 30-day check.

## 1. Make the 30-day check show its progress

Status: built, and proven on GitHub on 2026-12-31 from throwaway branches, each started by a push trigger of its own:

- [10 days](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52909903680) passed in 28 minutes. Each day's line has the time that day ended. Days 2 to 10 took 151 to 155 s, and day 10's archive was 27 MB, under its 42 MB limit.
- [A day limit of 1 s](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52909725376) stopped the run after day 1 and named the day.
- [A command limit of 5 s](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52910632382) ended `bake e2e` and reported it: the day stopped after 6 s. The [first try](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52909730799) took 56 s, because the kill missed the commands `bake` starts in sessions of their own.

Not proven until the workflow is on `main`: the weekly schedule and the start by hand. Tests check both in the workflow file only.

`long-run` ran for 83 minutes and printed nothing until the end, so nobody could tell a slow run from a stuck one.

- [x] The live log prints one line as each day ends, such as `day 12/30: 2026-01-12, 160 s, 29 MB`. Check it in the log while the job still runs: pytest hides printed output by default.
- [x] The check stops at the first day over the time limit or the archive limit, and names the day. Today it reports both only after day 30.
- [x] A command that hangs fails after its own time limit. Today only the 225-minute limit of the whole step stops it.
- [x] It runs weekly and by hand, no longer on pull requests. GitHub offers both only once the workflow file is on `main`, so say how to prove it before that.
- [x] The weekly run covers 10 days, about 28 minutes, and 30 days only when started by hand (agreed by the owner on 2026-12-31). The 90 MB archive limit is for day 30, so 10 days gets a lower one: day 10 was 27 MB.
- [x] Find out why a day got slower: about 160 s, from 113 s in the [run before it](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52875707166). The two suspects are the new `finish-day` step and a slower GitHub machine. Day 1 took 263 s of the 300 s allowed.

Found: mostly a slower GitHub machine, comparing the logs and artifacts with [the slow run](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52889470202).

- Every day was slower by 42 to 55 s, early and late alike, with the same archive sizes. pytest took 82:54, from 58:27.
- Unchanged work took 1.7 to 1.9 times as long: Polaris startup (median 1.90 to 3.34 s), Spark context start (1.00 to 1.71 s), Trino startup (4.44 to 8.45 s). Same runner image, another Azure region (`northcentralus` and `westus2`).
- `finish-day` costs little: the gap between the build's Trino ending and the export's starting went from a median 1.39 to 3.19 s, partly the machine too.
- The new dbt source tests run inside the build's Trino, whose lifetime grew 1.67 times, no more than the unchanged startups, so their own cost does not show.
- Day 1 keeps little margin under 300 s on such a machine, so a weekly run can fail on a slow one.

## 2. Run `e2e` in CD too

Status: follows the owner's rule that CI and CD run the same checks. Built.

`cd.yml` runs `test`, `lint`, `foreach-lint` and `foreach-test`, but not `e2e`. A push can skip the pull request, and a merge can skip the wait for its checks.

Accepted by the owner on 2026-12-31: CD runs queue, so a second merge soon after the first may wait for the first run's `e2e`, about 33 minutes.

- [x] `cd.yml` runs `e2e.yml` on a push to `main`. The deploy does not wait for it, by the owner's design, so CD publishes as fast as before.
- [x] The triggers table in `docs/reference/architecture.md` lists the checks that run on `main`.

## 3. Deploy from a pull request without waiting for `e2e`

Status: agreed by the owner on 2026-12-31. Built.

In a pull request, `deploy-d` started only after `e2e`. In [this run](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52889470585) the deploy took about 7 minutes, but the site was ready only after 41.

The owner on 2026-12-31: `deploy-p` need not wait either, since its approval gate is enough.

- [x] `deploy-d`, `deploy-n` and `deploy-p` in `ci.yml` no longer need `e2e`. `deploy-p` keeps its approval (`require_approval: true`).
- [x] `docs/reference/architecture.md` says that no deploy waits for `e2e`, and why: `p` is guarded by the approval.
