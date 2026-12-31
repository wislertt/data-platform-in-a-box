# data-platform-in-a-box

An end-to-end batch and streaming data platform for payments, with fraud detection (real-time and batch) as the thread through every part. One command runs a day of data through it in local Docker. CI runs it end to end, deploys a static site, then tears it down, for $0: GitHub's free Actions, Pages, GHCR and Releases are the only cloud, and nothing runs 24/7.

Work in progress. The batch path for payments works today. Streaming, fraud detection, governance and AI are planned.

## What runs today

For each logical date, the day of data a run is given as input:

1. A simulator in Go writes the day's payments to Postgres.
2. Spark copies them, and the ECB exchange rates, into Iceberg tables. The tables are in a Polaris catalog on a RustFS object store.
3. dbt on Trino builds the staging, dimension, fact and mart tables, and tests them.
4. Astro builds a static page from the daily mart.

[Contributing](CONTRIBUTING.md) has the setup. Then, with Docker running:

```sh
mkdir -p .scratch
bake up
bake e2e --logical-date 2026-01-01
bake e2e --logical-date 2026-01-02
bake query trino --sql "select * from pay.mart.payment_daily" --out .scratch/daily.json
bake query postgres --sql "select count(*) from payment" --out .scratch/source.json
bake measure 2-batch --logical-date 2026-01-03 --out .scratch/memory.json
bake state push --label 2026-01-03
bake state list
bake state pull
bake down --volumes
```

- `bake e2e 2-batch --logical-date 2026-01-04 --orchestrator airflow` runs the batch stage as an Airflow DAG instead.
- Dates run in order: the simulator refuses to skip one, or to start one before the last is finished.
- `bake query` needs the core that `bake up` starts.
- `bake state push` stops the core and saves its data. `bake state pull` puts the newest snapshot back while the core is stopped.
- `bake down --volumes` deletes the data. The snapshots stay in `.state/`.

[Bake in this repo](docs/reference/bake.md#commands) lists every command and its settings.

## How it fits together

| Part          | Built                                                                                                                 | Planned                                                                                   |
| ------------- | --------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------- |
| Generation    | a payments simulator in Go on Postgres                                                                                | the payments HTTP service, labelled fraud, a scenario calendar                            |
| Producer      | Spark from Postgres and the ECB, dbt on Trino over Iceberg tables in Polaris                                          | CDC through Debezium and Kafka, Flink fraud rules and card features                       |
| Consumer      | an Astro static site on GitHub Pages                                                                                  | the fraud model and its scoring service, a Text-to-SQL eval                               |
| Undercurrents | the platform (Compose, the object store, Postgres, Polaris, Trino), deploys, memory checks, Airflow for one batch run | an Airflow scheduler, data contracts and quality checks, OpenMetadata, Grafana, Terraform |

The whole platform needs more memory than a free runner has, so every run is staged: each stage starts its services, does one step of the day's run, writes to shared storage and stops. Streaming will run as a bounded job inside its stage, not beside batch, and event-to-alert latency will still be real and measured.

The environments are `d`, `n` and `p`. `p` is the public site at the root. `n` and `d` are served under `/n/` and `/d/`. Today each deploy starts from an empty platform and runs one logical date. Planned: `p` keeps its state between daily runs, `n` is replicated from `p`, and `d` is masked from `p`.

## Phases

Each phase ends green in CI and deployed. The [roadmap](docs/reference/roadmap.md#phases) holds each phase's cut line.

- **P0 Foundations** (in progress): the platform core, deploys to `d`, `n` and `p`, and `p`'s state carried between days.
- **P1 Batch** (in progress): the Go service and simulator, ECB rates, dbt layers on Trino, Airflow.
- **P2 Streaming**: Kafka, Debezium, Flink fraud rules and card features, dead-letter queues.
- **P3 Quality and governance**: data contracts, write-audit-publish, OpenMetadata, Grafana, the masker.
- **P4 AI/ML**: the fraud model and real-time scoring, Feast, Text-to-SQL, MCP.

## Why this language here

One language per component, each where it fits best. Java and HCL are planned. So are the uses marked with a star.

| Language   | Where                                                            | Why                                                                                           |
| ---------- | ---------------------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| Go         | payments simulator, payments service*                            | a common language for payment APIs, built to one small static binary                          |
| Java       | Flink DataStream card features, market connectors                | Flink's full DataStream API (keyed state, timers, side outputs) and the Kafka clients are JVM |
| Python     | Spark ingest, bake tasks, Airflow DAGs, ML*, Feast*, MCP server* | the language of Airflow, Feast and the ML tools, and of bake itself                           |
| SQL        | dbt models, Flink SQL fraud rules*                               | transforms and rules stay readable by analysts                                                |
| TypeScript | Astro site, DuckDB-WASM in-browser SQL*, Observable Plot charts* | the site runs in the browser                                                                  |
| HCL        | Terraform for buckets, roles, topics, dashboards                 | Terraform's own language                                                                      |

Rejected: Scala (fading for Spark, removed from Flink 2.0's APIs) and Rust (absent from data engineering postings; Java covers the connector).

## Known debt

- The object store's users and policies are created with RustFS's own admin CLI, `rc admin`, not a standard protocol. The calls are only in the RustFS adapter, `data-platform/undercurrents/platform/object-store/src/object_store/rustfs/`. Another store needs its own version of them.

## More

- [Architecture](docs/reference/architecture.md): each part, its role and the alternatives rejected.
- [Decisions](docs/adr/): the choices that are hard to reverse, with their reasons.
- [Glossary](GLOSSARY.md): the domain terms.
- [Contributing](CONTRIBUTING.md): setup and the commands to run.

## License

[Apache-2.0](LICENSE).
