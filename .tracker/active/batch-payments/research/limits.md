# Measured limits

From [CI run 52886341603](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52886341603), where every check passed, on `ubuntu-24.04-arm`. D7 is measured by the run named in its section.

## D6: peak memory

| Stage     | Total peak (bytes) | Limit (bytes, fixed) | Seconds | Largest containers (MB)            |
| --------- | -----------------: | -------------------: | ------: | ---------------------------------- |
| `2-batch` |      1,602,878,440 |        7,000,000,000 |   174.8 | trino 1091, spark 668, polaris 411 |
| `5-site`  |      1,516,335,268 |        7,000,000,000 |    33.3 | trino 802, site 518, polaris 411   |

## D7: the 30 days

From [CI run 52875707166](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52875707166) on `eba5f62` (branch `proof-long-run`), which passed: 30 days, 58 min 27 s in pytest. The numbers are from its `days.jsonl`.

| Measure                             |         Measured |            Limit |
| ----------------------------------- | ---------------: | ---------------: |
| Day-30 state archive                | 57,196,673 bytes | 90,000,000 bytes |
| Slowest day (day 1)                 |            208 s |            300 s |
| Every other day                     |     107 to 116 s |            300 s |
| Mean of days 3 to 7                 |          108.0 s |                  |
| Mean of days 26 to 30               |          114.8 s |                  |
| Growth (second mean over the first) |             1.06 |              1.5 |

A new limit changes `tests/acceptance/constants.py`, so a reviewer signs it.

## Job times

| Job           | Job time | Time in pytest | Limit  |
| ------------- | -------: | -------------: | ------ |
| `e2e`         |   22m13s |         21m51s | 60 min |
| `four-days`   |   17m56s |         17m35s | 60 min |
| `same-seed`   |   13m28s |         13m06s | 60 min |
| `memory`      |    4m56s |          4m35s | 60 min |
| `repo-checks` |      19s |             0s | 60 min |

No acceptance file is over 50 minutes. The `deploy-env.yml` stages keep their 30 minutes: the measured stages take about 3 minutes and 33 seconds, and in a [real deploy of `d`](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52882689213) their jobs took 4m26s and 2m10s.
