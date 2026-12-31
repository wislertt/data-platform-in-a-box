# Measured limits

From [CI run 52718653671](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52718653671) on `ef51309`, on `ubuntu-24.04-arm`. `long-run` did not run, so none of D7's three limits is measured yet and all stay "guess" in the spec.

## D6: peak memory

| Stage     | Total peak (bytes) | Limit (bytes, fixed) | Seconds | Largest containers (MB)                 |
| --------- | -----------------: | -------------------: | ------: | --------------------------------------- |
| `2-batch` |      1,678,428,340 |        7,000,000,000 |   125.1 | trino 1177, spark 591, polaris 395      |
| `5-site`  |      1,556,590,100 |        7,000,000,000 |    22.3 | trino 883, polaris 395, site-export 310 |

## D7: the 30 days

D7 waits for [run 52875707166](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52875707166), started on a throwaway branch, since `long-run.yml` cannot be dispatched until it is on the default branch.

To settle the three limits, take `days.jsonl` from a `long-run` run and keep each at about 1.5 times the measurement. A new limit changes `tests/acceptance/constants.py`, so a reviewer signs it.

## Job times

| Job           | Job time |          Time in pytest | Limit  |
| ------------- | -------: | ----------------------: | ------ |
| `e2e`         |   23m36s | 22m44s, one test failed | 60 min |
| `four-days`   |   17m02s |                  16m36s | 60 min |
| `same-seed`   |    9m41s |                   9m25s | 60 min |
| `memory`      |    3m39s |                   3m27s | 60 min |
| `repo-checks` |      12s |                      0s | 60 min |

No acceptance file is over 50 minutes. The `deploy-env.yml` stages keep their 30 minutes: the measured stages take about 2 minutes and under 30 seconds with images already pulled.
