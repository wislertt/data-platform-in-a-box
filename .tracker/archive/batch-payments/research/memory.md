# Memory proof

The ticket's proof peaked at 1,549,638,042 bytes of the 7,000,000,000 budget. The highest peak measured, 2,226,514,821 bytes, was in one extra step: a day landed by Spark while Trino ran.

## 30 days, then Trino and the toy dbt project (2026-12-31)

`memory_proof.py`, in this folder, in [run 52873954175](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52873954175) (commit `16a31c8` on the throwaway branch `proof-memory`: `48d6378` plus the workflow that starts the proof). All 40 steps passed:

- core up;
- 30 logical dates, 2026-01-01 to 01-30, each 1,000 payments filled with SQL and landed by `land-oltp`;
- Trino, the toy dbt project for three dates, a check that `raw` equals Postgres (30,000 payments) and a join over the 30 dates;
- extra, not in the ticket: 2026-01-31 landed by Spark while Trino still ran.

Peaks are bytes. Each column is one phase, and each cell the highest of its steps.

| Container              |      `core` | `spark` (30 days) |       `trino` | `spark-beside-trino` |
| ---------------------- | ----------: | ----------------: | ------------: | -------------------: |
| `trino`                |             |                   |   987,129,446 |          988,807,168 |
| `spark`                |             |       707,054,797 |               |          678,743,245 |
| `polaris`              | 325,268,275 |       404,226,048 |   436,312,474 |          434,110,464 |
| `postgres`             |  59,726,889 |        69,447,188 |    71,324,140 |           67,947,725 |
| `store`                |  33,858,519 |        56,056,873 |    58,856,571 |           59,863,204 |
| `polaris-bootstrap`    |           0 |                   |               |                      |
| **Total peak**         | 418,643,968 |     1,218,896,200 | 1,549,638,042 |        2,226,514,821 |
| Seconds, all its steps |          51 |               729 |            76 |                   24 |
| Longest gap, seconds   |         2.0 |               2.0 |           4.0 |                  2.0 |

Machine: GitHub-hosted runner `ubuntu-24.04-arm`: Ubuntu 24.04.5 LTS, 4 CPUs, Docker Engine 28.0.4 with 16,715,862,016 bytes of memory, 3 GiB of swap. Trino ran with a 1 GB heap in a 2 GB container.

### By day

The total peak of a `land-oltp` step rose a little over the 30 dates, with noise from day to day:

| Total peak, bytes       |               |
| ----------------------- | ------------: |
| Mean of days 1 to 5     | 1,121,791,771 |
| Mean of days 26 to 30   | 1,169,330,012 |
| Highest (day 20, 01-20) | 1,218,896,200 |

The rise is mostly in the containers that stay up: from day 1 to day 30 `polaris` went from 370 to 404 MB, `store` from 39 to 56 MB and `postgres` from 62 to 69 MB. `spark`, new each day, stayed between 606 and 707 MB with no clear trend. 30 days do not show whether the rise levels off.

### Limits of this run

- It did not ask Docker whether a container was OOM-killed, and it kept no container log or kernel log. No step failed and the output names no out-of-memory error.
- It did not run `5-site`, and its dbt project is the toy one. The section below measures both real stages.

## One day of each stage, from an empty platform (2026-12-30)

`tests/acceptance/test_memory.py` calls `bake measure` for `2-batch` and then `5-site`, logical date 2026-01-01, on one new platform. Both passed in the `e2e / memory` job of [run 52718653671](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52718653671) (commit `aaae392d`, branch `ci-acceptance`; other jobs of that run failed). The numbers below are the reports in its `diagnostics-memory` artifact.

Peaks are bytes.

| Container            |     `2-batch` |      `5-site` |
| -------------------- | ------------: | ------------: |
| `trino`              | 1,176,821,039 |   883,005,850 |
| `spark`              |   590,558,003 |               |
| `polaris`            |   395,103,437 |   395,313,152 |
| `postgres`           |    62,222,500 |    65,588,429 |
| `store`              |    44,805,652 |    44,491,080 |
| `payments-simulator` |             0 |               |
| `site-build`         |               |   287,624,397 |
| `site-export`        |               |   309,854,208 |
| **Total peak**       | 1,678,428,340 | 1,556,590,100 |
| Budget               | 7,000,000,000 | 7,000,000,000 |
| Seconds              |         125.1 |          22.3 |
| Longest gap, seconds |           4.0 |           3.9 |

- A blank cell means no sample saw that container in that stage.
- `payments-simulator` at 0 was seen by a sample that read no memory, so its peak is unknown.
- The total is the highest sum over containers at one sample, so it is less than the sum of the peaks above it.

Machine: GitHub-hosted runner, image `ubuntu-24.04-arm` (version 20261213.212.1). The job did not record the runner's Docker memory limit, total memory or CPU count.

## Reading the numbers

- Samples come about every 2 seconds, so a shorter peak can be missed. A run passes with up to 15 seconds without a sample: read each peak beside its longest gap.
- `docker stats` leaves out inactive file cache but counts active file cache, so a peak errs high.
- dbt runs on the host, outside Docker, and is not counted.
- A container without Compose labels is not counted.
