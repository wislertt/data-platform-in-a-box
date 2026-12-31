# Roadmap

[Architecture](architecture.md) says how each part is built.

## Phases

Each phase ends green in CI and deployed, so the repo is a working portfolio piece if work stops after any phase. Each phase has a cut line: the minimum that counts as done. What is above the cut line and not done by then moves to the next phase or to stretch. Stretch starts only after P3.

- **P0 Foundations:** planned PR by PR in [P0 pull requests](#p0-pull-requests). Cut line: the payments page deployed to `d`, `n` and `p` from a staged run with state carried between two runs.
- **P1 Batch:** partly built by the [batch payments milestone](#batch-payments-milestone). The full phase: check the Airflow logical-date mapping first, then Go source and simulator, ECB through Spark into Iceberg on the object store and Polaris, Trino, dbt, Airflow, dbt layers `stg`, `int`, `dim`, `fact`, `mart` with SCD2 for card and merchant, FX conversion, site pages from `mart`, incremental logical dates, stage handoff and fixtures, replicator with `--scale` (`d` gets an unmasked sample until P3). Measure snapshot size and the `n` full-refresh time. Cut line: `fact.payment` with its dimensions and one `mart` table on the site, built daily from the chain.
- **P2 Streaming:** Flink compatibility check (Flink 2.3 with Polaris and vended credentials) first, then Kafka, Debezium, schema registry, Flink SQL rules, Java card features, Java market connectors, DLQs, pipeline metrics on the site, `--rate` replay, stress run and scale page. Cut line: CDC through Flink rules into Iceberg with a DLQ; the market connector and stress run can slip.
- **P3 Quality and governance:** datacontract-cli, GX plus write-audit-publish, more dbt tests, OpenMetadata, OpenTelemetry and Grafana (Terraform-provisioned), scenario calendar, a determinism test over every stage, data quality page, masker for `d` with the boundary test. Cut line: write-audit-publish with quarantined days, the data quality page, and the masker.
- **P4 AI/ML:** model training, Feast, fraud model and real-time scoring, Evidently, embeddings, Text-to-SQL, MCP. Cut line: offline model scored against labels, plus Text-to-SQL eval on the site.

## Batch payments milestone

One milestone built P0 PRs 05 to 09, 11 and 14 together with the first part of P1. Its spec and tickets are in `.tracker/archive/batch-payments/`.

Built from P1:

- The payments simulator in Go, and ECB rates through Spark.
- dbt on Trino, with the layers `stg`, `int`, `dim`, `fact` and `mart`.
- SCD2 for card and merchant, and FX conversion.
- The payments page, built from `mart.payment_daily`.
- Incremental logical dates, and the handoff between stages.
- Airflow as an option for `2-batch` (`--orchestrator airflow`), one run at a time.

Left for P1:

- An Airflow scheduler, and the check of its logical-date mapping in a scheduled run.
- The payments HTTP service.
- Fixtures, and the replicator with `--scale`.
- The `n` full-refresh time and the snapshot size, measured.
- A daily run that keeps `p`'s state, which needs P0 PR 15.

## P0 pull requests

Each PR adds about one component, pins only the images its own components start, and ends with a demo. Rows are in build order. A PR's number is its ID, which the docs and the code use to name it, so a PR added later takes the next free number.

"Absorbed" means the batch payments milestone built it instead of a PR of its own. PR 04 is skipped for now: the object store leaf's `up` creates the buckets, so nothing waits for Terraform.

| PR                                  | Adds                                                                            | Demo                                                  | Blocked by |
| ----------------------------------- | ------------------------------------------------------------------------------- | ----------------------------------------------------- | ---------- |
| 01 Skeleton (merged)                | bake tooling, CI, tracker                                                       | lint and tests pass in CI                             | none       |
| 02 Docs (merged)                    | README, architecture, ADRs, glossary, site research                             | the plan reads in the repo                            | 01         |
| 03 Object store (merged)            | RustFS, the component shape, the leaf's pin file                                | the object store's tests pass                         | 01         |
| 16 Walking skeleton (merged)        | stub stages 2 and 5 (since replaced), `bake e2e`, e2e in CI, Pages              | `deploy-d` publishes the page under `/d/`             | 03         |
| 10 Deploy (merged)                  | env bakebooks, env locks, one job per stage, handoff                            | `deploy-d` deploys `d`; `main` deploys all three      | 16         |
| 05 Catalog (absorbed)               | Postgres and Polaris, catalog `pay`                                             | a table round-trips through Polaris                   | 03         |
| 06 Scoped credentials (absorbed)    | store IAM and STS, Polaris credential vending                                   | a write outside the table's location is refused       | 05         |
| 07 Batch write (absorbed)           | Spark                                                                           | the day's payments and ECB rates are in `raw`         | 06, 16     |
| 08 Query (absorbed)                 | Trino                                                                           | `bake query trino` reads the tables Spark wrote       | 07         |
| 09 Site (absorbed)                  | the payments page, exported through Trino                                       | the page shows the days in `mart.payment_daily`       | 08         |
| 11 State store (absorbed)           | `bake state` with `local` and `github-release` backends                         | a pulled snapshot carries on from its last date       | 10         |
| 14 Measure (absorbed)               | `bake measure`, the memory budget                                               | a report per stage                                    | 09         |
| 18 GitHub settings                  | GitHub settings as code (labels, merge settings, rulesets, environments, Pages) | the live settings match the code once it is on `main` | 10         |
| 15 Daily schedule                   | daily `p` run on `main`'s code, with its state kept between runs                | a dispatch advances `p` and publishes the site        | 11         |
| 12 Image upkeep                     | GHCR mirror, Renovate, archived-repo check                                      | Renovate opens a bump PR, the mirror copies it        | 03         |
| 13 Backup store                     | SeaweedFS adapter, compat job                                                   | the same conformance tests run on SeaweedFS           | 08         |
| 04 Terraform core (skipped for now) | buckets, state in the store with locking                                        | a second `bake up` plans nothing                      | 03         |
| 17 P0 milestone                     | `develop` squash-merged to `main`, `v0.1.0`                                     | the payments chain deployed to `d`, `n` and `p`       | 12, 13, 15 |

## Stretch

- ClickHouse for real-time OLAP
- Delta output beside Iceberg (delta-rs)
- Kubernetes with kind and Helm
- Contribute to `apache/terraform-provider-polaris` (no release yet), then move the Polaris `bake` step to it
- Market price charts, if the terms allow
