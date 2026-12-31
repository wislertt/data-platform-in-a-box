# Architecture

What exists today, from the P0 PRs merged so far and the batch payments milestone:

- The core that `bake up` starts: the RustFS object store, Postgres and the Polaris catalog, with their buckets, databases, principals and grants.
- Stage `2-batch`: a payments simulator writes to Postgres, Spark lands its tables and the ECB rates in `raw`, and dbt on Trino builds everything up to `mart.payment_daily`.
- Stage `5-site`: the payments page, built from an export of that mart.
- The commands around the stages: `bake e2e`, `query`, `measure`, `state` and `handoff`.
- The deploys of `d`, `n` and `p`, one CI job per stage.

Everything else on this page is the agreed design, not code yet. A section or a row that is not built says so, or names the phase (P0 to P4) or the P0 PR that builds it.

How the platform is built: each part, its role and the alternatives rejected for it. The [roadmap](roadmap.md) holds the phases and their cut lines, the [ADRs](../adr/) hold the reasons behind the decisions that are hard to reverse, and the [glossary](../../GLOSSARY.md) holds the domain terms. A `bake` command marked as planned is design vocabulary: the PR that builds it names it the same way.

## Constraints

- Local Docker only, no real cloud. GitHub's free services count as the cloud: Actions, Pages, GHCR, Releases.
- Nothing runs 24/7.
- In-demand tools first, heavy is fine, free or local only.
- Everything works locally without GitHub.

## Data

Built: the simulator and the ECB rates. Planned: the service's API, labelled fraud and the scenario calendar (from P1 to P3), and the market feed (P2).

| Source                                      | Kind                        | Notes                                                                                 |
| ------------------------------------------- | --------------------------- | ------------------------------------------------------------------------------------- |
| Go payments service plus simulator          | synthetic, OLTP in Postgres | today the simulator only, with a fixed seed and no fraud labels                       |
| ECB euro FX reference rates                 | real, batch                 | free, no key, daily on TARGET business days, from the ECB data API as CSV             |
| Coinbase public WebSocket (`market_trades`) | real, streaming             | no key, 8 unauthenticated messages per second per IP; Kraken WebSocket v2 as fallback |

- Until Flink arrives in P2, Spark reads the OLTP tables over JDBC and writes `raw.oltp_*`. From P2 on, CDC through Flink writes them.
- `bake -C data-platform/generation/payments-service simulate` writes one logical date of customers, cards, merchants and payments to the database `payments`. The first date can be any from 2026-01-01 on. After that it takes the next day, once the last one is finished, or a day it has already simulated, and refuses any other. The leaf's `finish-day` sets that mark, `finished` in `simulated_day`.
- Each logical date asks the ECB data API once. The answer is kept as received in the raw bucket, at `ecb/_logical_date=<date>/exr.csv`, and a rerun reads it from there. `ECB_SOURCE` names a CSV file or another series URL to use instead.
- Synthetic multi-currency payments convert with the real ECB rates (see "FX conversion").
- The market feed is an external feed: when Coinbase and Kraken are both unreachable, the run marks the source degraded and stays green. All streaming tests use the CDC stream, which the repo controls.
- The public site shows no price data from the market feed, only pipeline performance (events per second, lag, latency, freshness), until the Coinbase and Kraken market data terms are read and allow more. Raw trades exist only inside a run.

### FX conversion

Built in `int.payment_fx_converted`.

- A payment converts at the latest ECB reference rate published on or before its logical date. On a day that is not a TARGET business day (a weekend or a TARGET holiday) that is the previous business day's rate.
- The rate's own date is stored beside the converted amount, so a reader sees which rate was used.
- Converted amounts are for reporting only. The ECB publishes its reference rates "for information purposes only", and card networks that offer ECB-based conversion return the last published rate in the same way.
- No restatement: a converted amount is never recomputed when a later rate arrives.

### Scenario calendar

Built in P3. The simulator plans dated scenarios. The daily `p` run meets them in calendar order, and the e2e tests can force any one. Each has a test of its expected outcome.

| Scenario                                                   | Expected outcome                                                                                                  |
| ---------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| Schema evolution (planned migration, e.g. add `device_id`) | flows through CDC, schema registry (BACKWARD), Iceberg schema evolution and dbt contracts; consumers keep working |
| Breaking schema drift (type change, dropped column)        | caught: registry rejects it, contract check fails, OpenMetadata flags the change, the day is quarantined          |
| Late data                                                  | lands in the right logical date, no double counting                                                               |
| Duplicates                                                 | deduplicated, idempotent loads                                                                                    |
| External feed outage                                       | source shown degraded, run stays green                                                                            |
| Merchant re-categorised                                    | `dim.merchant` gets a new SCD2 row; reports show each payment under the category valid at payment time            |
| Fraud ring                                                 | caught by rules and/or model, compared against labels                                                             |
| Feature drift                                              | Evidently report flags it                                                                                         |

## Layout

The root holds the root bakebook, with its code in `scripts/bakefile/`. The leaves marked "exists" in the tree below are built; every other folder arrives with the first PR that puts a component in it.

The product's leaves sit in `data-platform/`, which separates them from the repo's tooling (`scripts/`, `tests/`, `docs/`). It holds the whole simulated platform, its sources and its users included. Inside it, four folders split by ownership, using the lifecycle and undercurrents of _Fundamentals of Data Engineering_ (Reis and Housley): generation, producer, consumer and undercurrents, as the [glossary](../../GLOSSARY.md) defines them.

Each leaf folder stands for one repo in a real data platform: one owning team, one toolchain, its own sub bakebook, its own tests and its own image pins. No leaf exists only to hold other leaves' pins, as no real repo does. The folders above the leaves only group repos by ownership, like teams in a GitHub org. Versioning and release stay one process for the whole repo.

- A Python leaf is its own project, with its own `pyproject.toml`, lockfile and environment; there is no uv workspace. `data-platform/undercurrents/platform/object-store/` already works this way.
- It uses another leaf's code only as a declared dependency, through a path source under `[tool.uv.sources]`, for example `data-kit = { path = "../data-kit", editable = true }`. Never through `sys.path`, `pythonpath` or a relative import.
- `platform-kit` is a library leaf, with no service of its own. It holds what every other leaf shares: the Compose project's name and network (`platform_kit.compose`), the image pins (`platform_kit.images`), and the platform config with its name builder (`platform_kit.naming`).
- Leaves that are not Python depend on each other only through data contracts (tables, topics, APIs).
- A leaf that is not Python still has a `bakefile.py`, with no `pyproject.toml`: bake runs it in the root's environment, and its commands run the leaf's own toolchain in that toolchain's pinned image. Two leaves work this way: `data-platform/consumer/site/` runs `npm` in the official Node image, and `data-platform/generation/payments-service/` runs `go` in the official Go image. So neither Node nor Go goes into `mise.toml`.

No numbers on the four ownership folders. Inside `data-platform/producer/`, numbers give the real order (ingestion, transformation, serving), which alphabetical sorting would scramble. A `storage/` folder is added only when it has content of its own: buckets and topics belong to the platform (see "Platform config"), and table definitions live with the job that writes them.

Data contracts sit at the two boundaries: generation to producer (CDC and event contracts) and producer to consumer (data product contracts).

One language per component, each where it fits best; the README has a "why this language here" table.

```
data-platform/
   consumer/
      ml/                     Python: Flyte workflows, fraud model training, scoring service, Evidently drift, LanceDB embeddings
      site/                   TypeScript: Astro static site (exists: the export and the payments page); DuckDB-WASM in-browser SQL and Observable Plot charts are planned
      text2sql/               Python: Text-to-SQL eval harness
   generation/
      payments-service/       Go: simulator on Postgres (exists); payments API (create, refund, settle), OpenTelemetry and scenario calendar are planned
   producer/
      1-ingestion/
         batch-ingest/        Python: Spark, the OLTP tables and ECB rates to raw Iceberg (exists)
         cdc/                 Debezium connector config, schema registry
         market-connectors/   Java (Gradle): Coinbase/Kraken WebSocket to Kafka
      2-transformation/
         dbt/                 SQL: dbt on Trino (stg, int, dim, fact, mart; Kimball with SCD2 snapshots), unit tests on DuckDB (exists)
         streaming/           SQL + Java (Gradle): Flink SQL fraud rules (MATCH_RECOGNIZE); DataStream card features (keyed state, timers, watermarks, side outputs, exactly-once into Iceberg)
      3-serving/
         features/            Python: Feast feature definitions (offline Iceberg, online Redis)
         mcp/                 Python: MCP server over metrics, lineage, freshness
         semantic/            metric definitions (dbt MetricFlow)
   undercurrents/
      data-management/        contracts (datacontract-cli), GX suites, OpenMetadata config
      env-data/               Python: replicator and masker (p to n, p to d), scale and rate knobs
      observability/          Grafana dashboards, alerts, DLQ monitors
      orchestration/          Python: Airflow 3, the DAG `batch_payments` over the steps of `2-batch` (exists)
      platform/               one leaf per component; Terraform projects core/, streaming/, observability/ are planned
         object-store/        Python + YAML: RustFS, one subfolder per option (exists)
         platform-kit/        Python + YAML: the code and the platform config the leaves share (exists)
         polaris/             Python + YAML: the Iceberg catalog and its setup (exists)
         postgres/            Python + YAML: the databases of Polaris and the payments service (exists)
         trino/               Python + YAML: the SQL engine (exists)
scripts/
   bakefile/               Python: the code behind the root `bakefile.py` (exists)
```

- Flyte lives with the ML team in `data-platform/consumer/`, folder `ml/`; Airflow in `data-platform/undercurrents/` drives the platform.
- The scoring service (P4) closes a loop: the Go service in generation calls it at payment time.
- Spin-up order: platform, generation, producer 1, 2, 3, consumer. The stage numbers of `bake e2e` encode it.
- A stage has no folder. Each producer or consumer job lives in its owner's leaf, and a stage is an entry in the root `bake e2e`'s stage list that names the leaf commands it runs. A stage has no Compose profile either: each leaf has its own Compose file, and the stage's list of leaf commands is in `scripts/bakefile/stages.py`.
- Security has no folder: the secrets list is the root `fnox.toml` (see "Secrets"), and CI scanning is the managed security workflow. The rest has no home yet: pinned actions, secrets in GitHub Environments, PII tags in OpenMetadata, the masker and its boundary test.

Languages: Go, Java, Python, TypeScript, SQL, HCL. Rejected: Scala (fading for Spark, removed from Flink 2.0's APIs); Rust (absent from data engineering postings, and Java covers the connector).

## Stack by lifecycle stage

Built: the source (the simulator), storage, the table format, the catalog, batch compute, the warehouse engine, the transform, and DuckDB and Astro for the site. Each other row is built in the phase that first needs it. The backup store is P0 PR 13, and Terraform starts with P0 PR 04.

| Stage                                      | Pick                                                                                                 | Rejected alternatives                                                        |
| ------------------------------------------ | ---------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------- |
| Source                                     | Go service plus Postgres                                                                             | Python script writing rows                                                   |
| CDC and messaging                          | Apache Kafka (KRaft), Kafka Connect plus Debezium (`quay.io` images), schema registry (Avro)         | Redpanda (lighter, less keyword value)                                       |
| Storage                                    | RustFS (S3 API, STS); SeaweedFS as the tested backup                                                 | MinIO (community edition archived), Garage (no STS), Ceph RGW (heavy)        |
| Table format                               | Apache Iceberg                                                                                       | Delta (stretch), Hudi, Paimon, DuckLake                                      |
| Catalog                                    | Apache Polaris (Iceberg REST)                                                                        | Lakekeeper, Nessie, Unity Catalog OSS                                        |
| Batch compute                              | Spark                                                                                                | Polars/DuckDB, Daft/Ray                                                      |
| Stream compute                             | Flink (SQL and Java DataStream)                                                                      | Spark Structured Streaming, RisingWave, Kafka Streams                        |
| Warehouse engine (the BigQuery equivalent) | Trino over Iceberg                                                                                   | StarRocks, Spark SQL                                                         |
| Edge engine                                | DuckDB: site, in-browser SQL, fast dbt tests                                                         |                                                                              |
| Transform                                  | dbt                                                                                                  | SQLMesh                                                                      |
| Semantic layer                             | dbt MetricFlow, if its licence and Trino support check out                                           | Cube Core (fallback)                                                         |
| Orchestration                              | Airflow 3 for the platform; Flyte for the AI/ML layer, triggered by Airflow when facts are published | Dagster (Prefect agreed to acquire it, July 2026), Prefect, Kestra, Temporal |
| Feature store                              | Feast: Iceberg offline store, Redis online store                                                     | Hopsworks                                                                    |
| Catalog and lineage                        | OpenMetadata (OpenLineage in, glossary, PII tags, profiler, MCP)                                     | DataHub (8 containers), Marquez (last release 2024-10)                       |
| Observability                              | OpenTelemetry, Prometheus, Grafana                                                                   |                                                                              |
| Platform config                            | Terraform (AWS provider for buckets, Kafka, PostgreSQL, Grafana providers)                           | OpenTofu (cheap to switch later)                                             |
| Serving                                    | Astro static site with DuckDB-WASM and Observable Plot, on GitHub Pages ([ADR 0008][adr-0008])       | Evidence (classic Evidence froze in February 2026), Observable Framework     |

### Version matrix

The versions of the components that run today are the pins in each leaf's `images.yaml`, and CI runs the batch chain on them. The other rows come from the version spike on `backup/prototype/version-matrix` (a branch that never merges) and are confirmed at each phase start.

| Component    | Version                                                           |
| ------------ | ----------------------------------------------------------------- |
| Object store | RustFS 1.1.0 (`rc` client 0.1.38); backup SeaweedFS 4.57, planned |
| Postgres     | 18.7                                                              |
| Polaris      | 1.9.1, Postgres JDBC metastore                                    |
| Iceberg      | 1.12.0 (Spark runtimes 3.5 to 4.1, Flink 1.20 to 2.3)             |
| Spark        | 4.1.4 on Java 21, Postgres JDBC driver 42.7.15                    |
| Trino        | 484 (REST catalog, OAuth2, vended credentials)                    |
| Go           | 1.27.5                                                            |
| Node         | 26.15.1                                                           |
| Flink        | 2.3.1 with the 2.3 Iceberg runtime, planned, checked at P2 start  |
| Kafka        | 4.4.0, KRaft, planned                                             |
| Debezium     | 3.7.1 from `quay.io` (Docker Hub stopped at 3.0.0), planned       |
| Airflow      | 3.4.1 on Python 3.14, on the host                                 |
| OpenMetadata | 2.1.x, planned                                                    |
| Terraform    | 1.10 or later (S3 backend locking with `use_lockfile`), planned   |

## Platform config

One committed file, `data-platform/undercurrents/platform/platform-kit/src/platform_kit/platform.yaml`, holds the business unit, the bucket suffix, the buckets, the catalog, its namespaces, and every principal with its access. `platform_kit.naming` turns it into names. Each core leaf's `up` reads the file and creates what is missing, and a second `up` changes nothing:

| Leaf           | Its `up` creates                                                                                           |
| -------------- | ---------------------------------------------------------------------------------------------------------- |
| `object-store` | seven buckets (`raw`, `int`, `stg`, `dim`, `fact`, `mart`, `exp-site`), the store users and their policies |
| `postgres`     | the databases `polaris` (with its schema `polaris_schema`) and `payments`, their roles and grants          |
| `polaris`      | the catalog `pay`, its six namespaces, the principals and their grants                                     |

Who may do what:

| Login         | Where    | Access                                                                            |
| ------------- | -------- | --------------------------------------------------------------------------------- |
| `sa-spark`    | Polaris  | writes `raw`                                                                      |
| `sa-dbt`      | Polaris  | writes `int`, `stg`, `dim`, `fact` and `mart`, may drop their tables, reads `raw` |
| `sa-trino`    | Polaris  | reads `dim`, `fact` and `mart`                                                    |
| `sa-polaris`  | store    | reaches the six table buckets, and vends credentials for them                     |
| `sa-spark`    | store    | writes `ecb/` in the raw bucket                                                   |
| `sa-site`     | store    | writes the `exp-site` bucket                                                      |
| `sa_polaris`  | Postgres | owns the database `polaris`                                                       |
| `sa_payments` | Postgres | owns the database `payments`                                                      |
| `sa_spark`    | Postgres | reads the database `payments`                                                     |

- Spark and Trino hold no store key for tables. Polaris hands them short-lived credentials for the one table they ask for.
- RustFS ignores the role ARN of an STS request, so there is no vending role: `sa-polaris` asks for each session itself, and Polaris narrows the session to the table.
- Taking a Polaris or object store grant out of `platform.yaml` revokes it at the next `up`. Postgres grants are only added: one taken out of the file stays until someone revokes it. A user or principal taken out of the file keeps its access until someone deletes it.

### Terraform

Planned: `core` in P0 PR 04, which is skipped for now, the streaming project in P2, and the observability project in P3. PR 04 moves the creation of buckets from the object store leaf's `up` to Terraform `core`.

Compose starts the containers; Terraform creates what lives inside them once they are up.

| Project                            | Applied in                  | Creates                                                                                                                                                 |
| ---------------------------------- | --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `platform/terraform/core`          | every stage, before its own | buckets (the `hashicorp/aws` provider against the store's S3 endpoint, so any S3 store works); Postgres roles, which the postgres leaf's `up` makes now |
| `platform/terraform/streaming`     | stage 1                     | Kafka topics, DLQ topics and ACLs; OLTP Postgres roles, Debezium's replication role                                                                     |
| `platform/terraform/observability` | stage 5                     | Grafana data sources, dashboards and alerts                                                                                                             |
| none                               | stages 2, 3, 4              | Spark and dbt create their own tables; nothing else to provision                                                                                        |

- Two things stay out of Terraform, as idempotent steps of `bake up`. Store users and policies are store-specific, so they stay behind the object store's adapter. Polaris's catalog, namespaces, principals and grants go through its REST API, because Apache's Terraform provider has no release yet and the one community provider is too young for the daily run.
- One project per stage, each with its own state, so a stage only plans what its services own. A single project would try to recreate Kafka topics during the batch stage, with no Kafka running. No `-target`.
- State lives in the object store through the S3 backend (`bkt-<env>-pay-tfstate-<suffix>`, path-style, AWS checks skipped, locking with `use_lockfile`), so it travels with the store's volume: stage handoff, `--from p` and fixtures carry it without extra steps. `bake` creates the state bucket with one CLI call before the first `init`.
- Every `bake up` plans, and `apply` runs only when the plan has changes. Kafka is not carried between runs, so the streaming project recreates its topics each run.
- No folder per environment: `d`, `n` and `p` have the same resources and differ in data volume and stages, which `bake` sets. Each environment's state is already separate (its own object store). If a real difference appears, it becomes a variable with `d.tfvars`, `n.tfvars`, `p.tfvars` chosen by `ENV`.

## Naming

The bucket, store user, Postgres role, catalog, namespace and table names are in use. Topics arrive in P2 and Grafana folders in P3.

Infrastructure names follow `<resource-type>-<env-code>-<description>` from Google's Security Foundations Blueprint. Names used inside SQL or Kafka follow that system's own convention instead, as real platforms do, so identifiers need no quoting.

| Resource                           | Pattern                                         | Example                                                                      |
| ---------------------------------- | ----------------------------------------------- | ---------------------------------------------------------------------------- |
| Bucket                             | `bkt-<env>-<bu>-<prefix>[-<platform>]-<suffix>` | `bkt-p-pay-raw-k3f9`, `bkt-p-pay-log-airflow-k3f9`, `bkt-d-pay-tfstate-k3f9` |
| Store user, Polaris principal      | `sa-<description>`                              | `sa-spark`, `sa-trino`                                                       |
| Postgres role                      | `sa_<description>`                              | `sa_payments`, `sa_spark`                                                    |
| Kafka topic                        | `<bu>.<source>.<entity>.v<n>`                   | `pay.cdc.payments.v1`, `pay.cdc.payments.v1.dlq`                             |
| Polaris catalog, Iceberg namespace | business unit code, data prefix                 | `pay`; `raw`, `int`, `stg`, `fact`, `dim`, `mart`                            |
| Iceberg table                      | `<prefix>.<name>` (see "Data prefixes")         | `raw.oltp_payments`, `fact.payment`, `dim.card`                              |
| Grafana folder                     | readable title                                  | `Payments Streaming`                                                         |

- `<bu>` is the code of the business unit ([glossary](../../GLOSSARY.md)), fixed in the platform config with its name: `pay` (payments). The code is 3 lowercase characters starting with a letter.
- `bake up` creates seven buckets: `bkt-<env>-pay-<prefix>-<suffix>` for each of the six namespaces, and `bkt-<env>-pay-exp-site-<suffix>`.
- The env code is in bucket names only. Catalog, namespace and topic names stay the same in every environment, so dbt models and Flink jobs need no per-environment names.
- The 4-character suffix is fixed in the platform config, not Terraform's `random_id`: a random suffix would change if state were lost and would break fixtures and the determinism test.
- Env codes in bucket names are possible because no environment copies another's files (see "Environment data").

## Data prefixes

The six namespaces exist, with the tables marked as built under [Tables in this domain](#tables-in-this-domain). The decision and its reasons are in [ADR 0006](../adr/0006-data-prefixes-on-every-surface.md). Medallion (bronze, silver, gold) stays as the concept in docs and diagrams; every name uses one closed set of data prefixes.

| Prefix | Medallion      | What it holds                                             | SSOT | Rebuildable  |
| ------ | -------------- | --------------------------------------------------------- | ---- | ------------ |
| `raw`  | bronze         | data as landed: append-only, never rewritten              | no   | no           |
| `int`  | between layers | intermediate working data, audit builds, quarantined rows | no   | yes, expires |
| `stg`  | silver         | conformed per source entity: typed, deduped, 3NF          | yes  | from `raw`   |
| `fact` | gold           | Kimball facts, one stated grain each                      | yes  | from `stg`   |
| `dim`  | gold           | Kimball dimensions, SCD2 where history matters            | yes  | from `stg`   |
| `mart` | gold           | derived, ready to use: wide tables, features, site tables | no   | yes          |
| `log`  | none           | ops logs (Airflow, services)                              | no   | not needed   |
| `exp`  | none           | data packaged to leave the platform (the public site)     | no   | yes          |
| none   | none           | platform config: `tfstate`                                | n/a  | n/a          |

SSOT test: prefix in {`stg`, `fact`, `dim`}. Everything else is derived and rebuildable by definition, with no doc lookup. `raw` is kept for rebuilds, but it is the landed source, not the agreed truth.

### Rules

1. One convention on every surface. The namespace carries the prefix and the table name does not repeat it (`fact.payment`, full name `pay.fact.payment`). Outside the catalog, where there is no namespace (site Parquet, DuckDB), the name is `<prefix>__<name>` (`exp__payment_daily.parquet`).
2. Closed set. A new prefix joins only with a policy row (retention, writers, readers) that no existing prefix covers. Reuse over invent. `exp` joins because the public site is a real outbound flow.
3. SSOT by placement. Only the owning pipeline's principal can write to `stg`, `fact` and `dim` (Polaris grants), so a hand-made table cannot become SSOT. Promotion means rebuilding it as a dbt model through a PR, never renaming it in place.
4. Every table dbt builds has a model contract, an owner, a description and column descriptions. The one exception is a snapshot (`dim.card_history`, `dim.merchant_history`): dbt gives snapshots no contract. The dbt leaf's tests fail on a model that misses one of these. A check for tables outside the six namespaces is planned.
5. Metadata columns on every table: `_logical_date`, `_loaded_at` (UTC), `_source`.

### Date and time

1. A column ending in `_at` is a timestamp in UTC; a column ending in `_date` is a calendar day.
2. `<stem>_tz` holds the zone for `<stem>_at`. An entity's own zone is `tz` on its table.
3. Zones are strings with IANA names (`Asia/Bangkok`), never offsets. Times use native types, never strings or epoch numbers. A source that sends only an offset keeps it as `<stem>_utc_offset_min`.
4. A leading `_` marks platform metadata (`_loaded_at`, `_logical_date`, `_source`).
5. A logical date is a UTC calendar day. A local cut-off, if one is ever needed, takes its zone from config.
6. `_loaded_at` is the one allowed wall clock read: the run's entry point reads it once and passes it in. Determinism tests leave it out.

### Policy per prefix

The principals `sa-spark`, `sa-dbt` and `sa-trino` exist, with the access in "Platform config". The other principals, and every retention and maintenance rule, are planned.

| Prefix               | Writers (principal)                                           | Readers                                 | Retention and maintenance                                             |
| -------------------- | ------------------------------------------------------------- | --------------------------------------- | --------------------------------------------------------------------- |
| `raw`                | `sa-spark` (ECB, and `raw.oltp_*` until P2), `sa-flink` (CDC) | pipelines only                          | rolling window (the state size cap), never rewritten, compaction only |
| `int`                | any pipeline                                                  | pipelines only                          | expires after 7 days; replay window for quarantined rows              |
| `stg`, `fact`, `dim` | owning pipeline: `sa-dbt`; `sa-flink` for `fact.fraud_alert`  | analysts, Text-to-SQL, Feast            | kept; snapshot expiry and compaction                                  |
| `mart`               | `sa-dbt`, `sa-feast`, `sa-ml`                                 | broad: site build, Text-to-SQL, scoring | rebuilt freely                                                        |
| `log`                | services                                                      | ops                                     | 7 days                                                                |
| `exp`                | site build, only after a PII check                            | Pages deploy                            | latest build only                                                     |

Text-to-SQL (P4) uses a read-only principal on `fact`, `dim` and `mart` only: never `raw` or `int`, and PII columns through masked views. That is the access control demo.

### Tables in this domain

Built:

| Table                                      | Grain or content                                                               | Written by      |
| ------------------------------------------ | ------------------------------------------------------------------------------ | --------------- |
| `raw.oltp_payments`                        | the payments created on each logical date                                      | Spark (stage 2) |
| `raw.oltp_cards`, `raw.oltp_merchants`     | a full copy of the source table on each logical date                           | Spark (stage 2) |
| `raw.ecb_fx_rates`                         | the rates each logical date fetched, in units of the currency per euro         | Spark (stage 2) |
| `stg.payment`                              | one row per payment                                                            | dbt             |
| `stg.card`, `stg.merchant`                 | one row per entity version, typed and deduped                                  | dbt             |
| `stg.fx_rate`                              | one row per logical date and currency: the latest rate published by then       | dbt             |
| `int.payment_fx_converted`                 | each payment's amount in euros, with the rate and its date                     | dbt             |
| `dim.card_history`, `dim.merchant_history` | the dbt snapshots behind the two dimensions                                    | dbt             |
| `dim.card`, `dim.merchant`                 | SCD2 (`valid_from`, `valid_to`, `is_current`, surrogate key)                   | dbt             |
| `fact.payment`                             | one row per payment attempt, keyed to the dimension rows valid at payment time | dbt             |
| `mart.payment_daily`                       | one row per day and merchant risk category: counts and euros                   | dbt             |

Planned:

| Table                                      | Grain or content                                                        | Written by      |
| ------------------------------------------ | ----------------------------------------------------------------------- | --------------- |
| `raw.oltp_customers`                       | CDC rows as received; the other `raw.oltp_*` tables move to CDC with it | Flink (stage 1) |
| `int.quarantine__ecb_fx_rates`             | rows that fail typing or basic rules, with a reason column              | Spark           |
| `int.wap__<namespace>_<table>`             | the day's audit build before publish                                    | dbt             |
| `stg.customer`                             | one conformed row per entity version, typed and deduped                 | dbt             |
| `dim.customer`, `dim.currency`, `dim.date` | type 1 dimensions                                                       | dbt             |
| `fact.refund`, `fact.settlement`           | one row per refund, one per settlement                                  | dbt             |
| `fact.fx_rate_daily`                       | periodic snapshot: one row per currency per TARGET business day         | dbt             |
| `fact.fraud_alert`                         | one row per alert raised, by Flink rule or model                        | Flink (stage 1) |
| `mart.fraud_daily`, `mart.merchant_risk`   | wide, prejoined tables for the site and Text-to-SQL                     | dbt             |
| `mart.card_features`                       | streaming and batch card features (Feast offline source)                | Flink, dbt      |

- SCD2 in use: a payment joins the card and merchant versions valid when it was created, so `mart.payment_daily` counts it under the merchant's risk category at that moment, not today's. The scenario calendar (P3) will re-categorise a merchant on a planned date, with a test.
- Buckets, one per prefix (local buckets cost nothing, and each is a unit of policy): the seven under "Naming" exist. Planned are `-mart-ml-` for model files and drift reports, `-log-airflow-`, and `bkt-<env>-pay-tfstate-<suffix>`. Each namespace's location is its prefix's bucket.
- dbt: the folders `stg`, `int`, `dim`, `fact` and `mart` under `models/` are the namespaces, through a `generate_schema_name` override. A `generate_alias_name` override drops the prefix from the table, so `stg__payment.sql` builds `stg.payment`. Both are the same in every environment. Each run rebuilds every model in full from `raw` and the snapshots.

## Data quality

Built: the dbt tests, unit tests and model contracts, which run in every `2-batch`. The other tools, the write-audit-publish steps and the site's data quality page are planned for P3. One tool per layer.

| Layer                                              | Tool                                                  | Catches                                 |
| -------------------------------------------------- | ----------------------------------------------------- | --------------------------------------- |
| Producer and consumer boundary (Kafka topics, CDC) | datacontract-cli (Open Data Contract Standard)        | schema and meaning broken at the source |
| `raw` tables (Spark output)                        | Great Expectations (GX Core)                          | bad raw data; gates write-audit-publish |
| `stg`, `fact`, `dim` (SSOT)                        | dbt tests, dbt unit tests, model contracts (required) | broken transform logic                  |
| `mart`                                             | dbt tests                                             | broken derived tables                   |
| Over time                                          | OpenMetadata profiler and test suites                 | freshness, volume, anomaly trends       |
| ML features                                        | Evidently                                             | feature and prediction drift            |

Write-audit-publish, so a failure leaves prod at yesterday and the site shows the day as quarantined:

- `raw`: Spark writes the new logical date to an Iceberg branch, GX runs on the branch, and only a pass fast-forwards it into `main`. A failed branch is kept for inspection.
- `stg`, `dim`, `fact`, `mart`: dbt builds the day into `int.wap__*` audit tables, dbt tests run there, and only a pass publishes into the target namespace. Trino's support for writing to Iceberg branches is doubtful, so dbt does not rely on it.

The site will have a data quality page with each day's results by layer.

## Dead-letter queues

Built in P2. Record-level failures go to a dead letter: not silently dropped, and not failing the whole run.

| Where                 | Bad record                          | Goes to                                                                                    |
| --------------------- | ----------------------------------- | ------------------------------------------------------------------------------------------ |
| Java market connector | malformed exchange message          | `pay.market.trades.v1.dlq` topic                                                           |
| Java DataStream job   | undeserializable or invalid event   | DLQ topic through a side output                                                            |
| Flink SQL rules       | rows failing validation             | DLQ sink table through a validation view (not `ignore-parse-errors`, which drops silently) |
| Spark `raw` ingest    | rows failing parsing or basic rules | `int.quarantine__<table>` Iceberg table with a reason column (7-day replay window)         |

- Kafka Connect's DLQ settings apply to sink connectors only, and Debezium is a source connector. A breaking change at the source makes the registry reject the schema and the Debezium task fail. Detection is connector status monitoring plus the contract check, not a DLQ.
- Replay: `bake dlq replay <topic>` reprocesses dead letters after a fix.
- DLQ size and oldest-message age go to Grafana and the site; scenario tests assert the expected DLQ counts.

## AI layer

Built in P4, except the Steering files, which exist (P0 PR 01).

- Repo: Steering files (`AGENTS.md` and what it points to) from bakefile's Factory.
- Text-to-SQL eval: golden questions against Trino and the semantic layer.
    - Ollama with a small cached model on every CI run, after heavy services stop.
    - Claude baseline on manual dispatch, key in the `p-approval` GitHub Environment behind approval.
    - Eval with and without OpenMetadata context (descriptions, glossary, PII tags; PII columns never shown to the model).
    - Scores published on the site.
- MCP: a Python MCP server over metrics, lineage and freshness, plus OpenMetadata's built-in MCP server.
- ML: Flyte runs the fraud model (trained on Feast point-in-time features, scored against the simulator's labels), LanceDB embeddings, Evidently drift, and the Text-to-SQL evals. Whether Flyte stays is still open ([ADR 0002](../adr/0002-airflow-for-platform-flyte-for-ml.md)).
- Real-time scoring: the Go service calls a Python scoring service at payment time, which reads online features from Redis. The site shows scoring latency. Cut line if P4 runs long: offline only.
- The site compares Flink rules and the ML model against true fraud labels.

## bake

The root commands of this platform are `up`, `down`, `console`, `e2e`, `query`, `measure`, `state`, `handoff`, `publish-site` and `leaf new`. The planned ones are named as such below.

- Root bakebook: `ZervFlowFactory`, `PythonSpace`, `MetaBakebook`, `PreCommitSpace`, `LocalMarkdownTrackerFactory`, `BaseFactory`, `SecurityGitHubActionsSpace`, `RenovateSpace` and `ZervFlowGitHubSettingsSpace`. They write the Steering files, the tracker layout, the managed `ci.yml`, `cd.yml`, `lint.yml`, `test.yml`, `semantic-pull-request.yml` and `security.yml`, and `.github/settings.yml`. `bake lint` also checks every relative link and anchor between the Markdown files, offline.
- Each leaf folder of the tree is a SubBakebook with its own environment, listed in the root bakebook's `sub_bakebooks`. Leaves are linted and tested through `bake foreach lint` and `bake foreach test`, locally and in CI (`.github/workflows/foreach-lint.yml` and `foreach-test.yml`), so a leaf needs no root command of its own. Before `bake foreach` and before `e2e` calls a leaf, the root bakebook runs `uv sync` in each Python leaf that has no `.venv` yet: without one, `uv python find` walks up to the root's `.venv`, and bake loads the leaf's bakefile there, where the leaf's own package is missing. `CORE_LEAVES` holds the leaves `bake up` starts: the object store, Postgres and Polaris. `JOB_LEAVES` holds every other leaf: those that run jobs, Trino, which a stage starts and stops, the orchestration leaf, and the library `platform-kit`.
- The site leaf's `lint` (`tsc --noEmit`) and the first half of its `test` (`node --test`) run in its pinned Node image on a copy of the leaf, installed with `npm ci --ignore-scripts` from the committed `package-lock.json`. The second half of `test`, `data-platform/consumer/site/tests/test_payments_chain.py`, starts the core and Trino in a Compose project of its own, runs the export and the build against them, and deletes them again. Its `package.json` overrides `css-select` and `css-what` so that `svgo`, which astro pulls in, accepts a `domutils` without the Trivy findings; drop both once `svgo` asks for `css-select` 7 itself.
- The payments service leaf's `lint` runs `go vet` and `gofmt -l`, and its `test` runs `go test`, all in its pinned Go image. The pytest tests that follow use a Postgres in a Compose project of their own.
- `up` and `down` start and stop the core only; `up <stage>`, which adds one stage on top, is planned. `up` is a stepped command (one step per core component) that calls each component leaf's own `up`, which writes the leaf's image env file first; `down [--volumes]` stops the whole shared Compose project at once. A leaf's own `down` stops only the services in its own Compose file, without `--remove-orphans`, so other components keep running. A new core component adds its leaf and its Compose service to `CORE_SERVICES` in `scripts/bakefile/stages.py`, which gives `up` one more step. `console` prints the URL and login of the object store's web console, from the leaf's own `console`. The object store leaf's `up` also writes a gitignored `.aws/config` with the store's root key as the default, a profile each for `sa-spark` and `sa-site`, and the current S3 endpoint, and `mise.toml` points `AWS_CONFIG_FILE` and `AWS_SHARED_CREDENTIALS_FILE` at it, so `aws` inside the repo reaches the local store. Then it creates the missing buckets and store users for `ENV` (see "Platform config"). The leaf's `network` prints, as JSON, the Docker network the store runs on and its S3 endpoint on that network, for a leaf that runs containers beside the store. The root reads the network from `platform_kit.compose` (`project_network`) and the endpoint from the `object_store` package.
- The root and seven leaves pick their per-environment values from `ENV` through Env Bakebooks (see "Environments and CI"): the object store, Postgres, Polaris, Trino, the payments service, the batch ingestion leaf and the site. The dbt leaf, the orchestration leaf and `platform-kit` do not read `ENV` and have none.
- `e2e [STAGE] --logical-date YYYY-MM-DD` runs one logical date through the stages (see "Running end to end").
- `handoff save --to DIR` and `handoff load --from DIR` carry the core's volumes between stage jobs (see "Handoff between stages").
- `publish-site --site DIR` publishes a built site to `ENV`'s `site_folder` of `origin`'s `gh-pages` branch with `scripts/bakefile/pages.py` (see "Environments and CI"); `p`'s folder is the root.
- `query trino --sql SQL --out FILE` runs SQL in the catalog `pay` and writes the rows to `FILE` as JSON. It needs the core up, starts Trino when it is down and then stops it again. `--principal` picks the login (default `sa-dbt`), and a Trino that runs as another one is refused. `query postgres` does the same on the database `payments` as `sa_payments`. Repeat `--sql` for more statements.
- `measure STAGE --logical-date D --out FILE` runs one stage under a memory budget (see "Running end to end").
- `state` keeps snapshots of the core's volumes (see "State between runs").
- `leaf new PATH --description TEXT` creates a Python leaf and prints the steps left by hand.
- Planned root commands: `check-archived-repos` (PR 12), `fixtures` (P1), `dlq` (P2).
- The longer code behind the root bakebook lives in `scripts/bakefile/` (see [bake.md](bake.md)), with its tests in `tests/`. A module there that other projects could use, such as `handoff.py` or `pages.py`, takes every project value (`pay`, env codes, repo names) as a parameter and imports only `bake`, `bakelib` and its own dependencies, never this repo's code (so not `scripts.bakefile.locations` either), so it can move to bakefile's `bakelib` later. This is a convention that review keeps; no lint check enforces it.
- Pinned to bakefile 0.0.156 or later: `_before_foreach` and the glossary map need it.
- Plain commands in the bakebooks first. A Compose, JVM (Gradle) or Terraform Space goes to the bakefile backlog only after the same pattern has repeated here, so this project does not turn into a second one.

## Running end to end

The staged run has two stages today: stage 2 and stage 5. Stage 0 arrives in P1, stage 1 in P2, stage 3 in P3 and stage 4 in P4.

The whole platform at once needs about 25 to 30 GB of memory, which fits neither a GitHub runner (16 GB) nor a default Docker Desktop VM. So the only run mode is staged, locally and in CI alike ([ADR 0004](../adr/0004-staged-runs-with-independent-deterministic-stages.md)).

A stage is a group of services that must run at the same time because they talk to each other. It does one step of the logical date, writes its outputs to shared storage, and stops. Each stage is one entry in `bake e2e`'s stage list and one CI job of a deploy.

A stage is named `<number>-<short name>` (`2-batch`) everywhere: the command argument, the name `stage-2-batch` of its CI job and the artifact of a deploy, with no bare alias. Stages have no folders (see "Layout").

`bake e2e [STAGE] --logical-date YYYY-MM-DD` has the stages `2-batch` and `5-site` so far:

- Without `STAGE` it runs every stage in number order; with one it runs that stage alone. An unknown stage fails with the list of stage names, and a missing `--logical-date` fails: no run falls back to today.
- Its entry point reads the wall clock once, as UTC, for `_loaded_at`, and passes it into each job with the logical date. No job reads the clock.
- It runs `bake up` only when a core service is down, and afterwards stops only what was down before, also when the start or a stage fails. With nothing running in the Compose project before, that is `bake down`; otherwise it is the own `down` of each core leaf that was down, in reverse order, so your other services keep running. It never passes `--volumes`, so a second logical date builds on the first.
- It builds the bucket names from the platform config and reads the store's S3 endpoint, and hands both to each job, with the store's keys through `AWS_CONFIG_FILE`; jobs build no names.
- `2-batch` runs these steps in order, and a failed step ends the run:
    1. The payments service leaf's `simulate` writes the day to Postgres, from the seed `SIMULATOR_SEED` (default 42).
    2. The batch ingestion leaf's `land-oltp` lands the OLTP tables in `raw`.
    3. Its `land-ecb` lands the ECB rates.
    4. Spark has exited by now, so Trino starts as `sa-dbt`: the two together would not fit in memory.
    5. The dbt leaf's `build-day` runs `dbt build` on Trino, which builds and tests every model up to `mart.payment_daily`.
    6. The payments service leaf's `finish-day` marks the day as finished, only when the build passed. Until then `simulate` refuses the next day: its changes would overwrite cards and merchants not yet copied, and building it first would leave the day out of the history tables for good.
    7. Trino stops, also when the build fails, unless it was already running before.
- A stage uses the Trino it finds only when that one runs as the stage's own principal, and refuses it otherwise. While `2-batch` or the export of `5-site` runs, `bake query trino` waits, so it cannot stop the Trino in use.
- `5-site` runs the site leaf's `export`, then its `build`, each in the site leaf's pinned Node image (`data-platform/consumer/site/images.yaml`, named through `IMAGE_REGISTRY`) on the core's Compose network. The root passes the site leaf that network and the store's endpoint on it (`http://store:9000`). Before `export` the root starts Trino as `sa-trino`, and stops it afterwards, also when the export fails; one already running as `sa-trino` is left alone. `export` reads `mart.payment_daily` through Trino and writes it to `exp__payment_daily.parquet` in `bkt-<env>-pay-exp-site-<suffix>`, replacing the last export. `build` runs `astro build --base <base>`: the index page reads the export with DuckDB at build time and shows the last logical date, the payment count, the total in EUR and one row per date and merchant risk category; a missing export fails the build. Both use the store's `sa-site` keys. The base is the repo's Pages prefix plus `ENV`'s `site_folder`: `/data-platform-in-a-box/d/`, `/data-platform-in-a-box/n/`, or `/data-platform-in-a-box/` for `p`. The prefix is one value, `site_base_prefix` in the root `bakefile.py`, which the root passes to the site leaf as `SITE_BASE_PREFIX`; a custom domain later sets it to `/`. Locally the page builds under the same base, so the e2e test checks the links Pages serves. The root has `build` write the site to the gitignored `data-platform/consumer/site/build/<compose project>/` (`built_site_dir` in `scripts/bakefile/locations.py`), so two worktrees never overwrite each other's. DuckDB-WASM and Observable Plot on the page are planned.

A run ends at the built page; `bake e2e` publishes nothing. A deploy runs each stage as its own CI job and publishes the last stage's page through `bake publish-site` (see "Environments and CI").

Each stage's own services start, work and stop in turn inside the run. Stages 2 and 5 exist, with the parts named above; the rest of this table is planned.

| Stage                       | Runs                                                                                                                            | Reads                                                       | Writes                                                                          |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------- | ------------------------------------------------------------------------------- |
| 0. env data (`n`, `d` only) | read-only copy of `p`'s store and Postgres, replicator or masker                                                                | `p`'s latest snapshot                                       | OLTP history, `raw.*`, the day's OLTP writes to replay in stage 1               |
| 1. streaming                | Postgres, Go service plus simulator, Kafka, Debezium, schema registry, Flink, Java market connector, Redis plus scoring service | yesterday's state and model; in `n` and `d`, stage 0's copy | `raw.oltp_*`, `fact.fraud_alert`, `mart.card_features`, DLQs, streaming metrics |
| 2. batch                    | Spark, Trino, dbt                                                                                                               | `raw`, ECB rates                                            | `stg`, `dim`, `fact`, `mart`, quarantine tables, write-audit-publish results    |
| 3. catalog                  | OpenMetadata, OpenSearch                                                                                                        | tables, dbt artifacts, lineage events                       | catalog snapshot, profiler and quality results                                  |
| 4. AI                       | model training, Feast, Ollama                                                                                                   | `fact`, `dim`, `mart`, catalog snapshot                     | new model, drift report, Text-to-SQL scores                                     |
| 5. observability and site   | Prometheus, Grafana, Astro site build                                                                                           | everything above                                            | dashboards, built site                                                          |

- Core services run under every stage: the object store, Polaris and its Postgres. An Airflow service with a scheduler is planned.
- `bake` sequences the stages and, by default, runs each stage's jobs directly. `bake e2e 2-batch --logical-date D --orchestrator airflow` hands the steps of `2-batch` to Airflow instead:
    - The DAG `batch_payments` has one task per step, and each task runs the leaf command that `bake` would run. The steps come from `scripts/bakefile/stages.py`, so there is one list.
    - It runs once, through `airflow dags test` on the host. Airflow's home and SQLite file are in the leaf's gitignored `.airflow/<Compose project>/`.
    - Trino stops when a later step fails, and the command keeps the failed step's exit status.
    - It refuses an `ECB_SOURCE` URL with a login or a query, because Airflow logs each step's arguments.
    - Airflow runs on the host, so `bake measure` does not count its memory.
- Memory target: each stage peaks at 8 GB or less (Spark in local mode, one Flink JobManager and TaskManager, single-node Trino, Airflow `LocalExecutor`, capped heaps). A stage over the target splits.
- `bake measure STAGE --logical-date D --out FILE` checks it. It runs `bake e2e STAGE` and samples `docker stats` about every 2 seconds. `FILE` gets the total peak, the peak of each container, the duration and the longest gap between samples, as JSON. Over the budget it exits 1, with the file still written. More than 15 seconds with no good sample also exits 1, with no file. The default budget is 7,000,000,000 bytes, a little under the target, and `--budget-bytes` sets another. dbt runs on the host, so its memory is not counted.
- In CI run 52718653671 `2-batch` peaked at 1,678,428,340 bytes and `5-site` at 1,556,590,100. The CI job `memory` measures both on every PR. Each later phase measures its own stage when it builds it.
- Streaming will run as a bounded job: Flink will process the day's CDC and stop with `--drain` to a savepoint, so Iceberg commits stay exactly-once. Event-to-alert latency will be real and measured, but streaming will not run beside batch.
- Real-time scoring in stage 1 uses the model trained in stage 4 the day before, as in production.
- Day 1 has no model: stage 1 raises alerts with the Flink rules only until stage 4 has trained the first model, and the site marks those days as rules only.
- Stage 0 runs only in `n` and `d`. In `p`, stage 1 creates the day's data itself: the simulator writes the OLTP, and Debezium and Flink land it in `raw`. ECB rates are pulled in stage 2.
- Planned order inside a stage, once Terraform exists: Compose up, `terraform apply` for `core` then the stage's own project (if any), pipelines, Compose stop.
- `bake up <stage>` (planned) starts the core plus one stage from the last state, for working on one part without the rest.

### Handoff between stages

Everything a stage writes ends up as files in two Docker volumes:

- `store-data`, the object store's volume: Iceberg data and metadata files, the ECB files and the site export. Reports, models and Terraform state join it later.
- `postgres-data`, the Postgres volume: Polaris's catalog (which tables exist, their current snapshot), and the OLTP database `payments`, with the dates the simulator has done, and whether each is finished, in its table `simulated_day`.

Locally `bake e2e` without a stage moves nothing: the volumes stay on disk between stages. To carry them to another job or machine, two root commands work the same locally and in CI, with `scripts/bakefile/handoff.py`:

- `bake handoff save --to DIR` runs `bake down` (no `--volumes`), then writes one `<volume>.tar` per Docker volume labelled with the core's Compose project, and a `volumes.json` with each volume's name, into `DIR`, which must be absent or empty. It refuses a project that has no volumes, or whose last load did not finish. The handoff stops every service before it copies the service's files, so the copy is consistent and Postgres needs no dump.
- `bake handoff load --from DIR` refuses while the project has any container, running or stopped, when `DIR` lacks an archive that `volumes.json` names or holds one that cannot be restored, when a volume it would fill exists and is not the project's, or when the BusyBox image cannot run. After those checks it replaces the project's volumes with the archives in `DIR`. A load that stops part way leaves the volume `<project>_load-unfinished`, which has no Compose label, so `docker compose down --volumes` leaves it. `save` refuses until a load finishes or `bake down --volumes` deletes every volume. `bake down --volumes` refuses while a save or load runs, and fails when a container still holds a volume. The next `bake e2e <stage>` starts the core on the loaded volumes.
- The archive is named by the Compose volume key, not the project, so save and load may run under different project names. `load` restores each volume under the name Compose gives it: the saved name when the Compose file sets `name:`, else `<project>_<volume>` for the loading project. A new volume in the core joins the handoff with no change to it. The tar runs in the BusyBox image pinned in the root `images.yaml`.

In CI each stage job of a deploy loads the previous stage's artifact, runs its stage, saves and uploads its own (see "Environments and CI"). Kafka, Flink checkpoints and OpenSearch are not carried: each finishes inside its own stage.

### Stages run on their own

Built: the chain, and the last state as local snapshots. Planned for P1: fixtures, `bake fixtures` and `bake up <stage> --from p`.

A stage needs only its inputs, not the stage before it. Input comes from one of three places:

| Source     | What                                                                                             | Used by                                                  |
| ---------- | ------------------------------------------------------------------------------------------------ | -------------------------------------------------------- |
| Chain      | the previous stage just ran                                                                      | `bake e2e`, deploys, the daily run                       |
| Last state | `p`'s release asset or local `./.state/`                                                         | `bake up <stage> --from p`, local work on realistic data |
| Fixture    | a small boundary snapshot per stage, generated from the seed (a few logical dates, small volume) | PR checks, fast stage tests                              |

- Each stage boundary is a contract: a defined set of Iceberg tables and schemas, the same ones the data contracts describe.
- `bake fixtures refresh` reruns the chain on the seed and saves fresh boundary snapshots. Full e2e always runs the real chain, so a stale fixture cannot hide a break for long.
- Fixtures are assets of a `fixtures` release, listed in a committed manifest (name, sha256) and cached in a gitignored folder. No data file goes into git.
- Fixtures prove the logic; volume-dependent results (performance, drift, model quality) come from the chain on real state.

### Determinism

The rules hold for every stage. Part of the test exists; the rest is planned for P3.

A stage's output depends only on its input snapshot, the logical date and its config. Running it in the chain or alone on the same input gives the same table contents (not identical files).

| Source of difference                        | Rule                                               |
| ------------------------------------------- | -------------------------------------------------- |
| Wall-clock time                             | the logical date is passed in; no `now()` in logic |
| Randomness (simulator, training, sampling)  | fixed seeds                                        |
| Kafka arrival order, Flink processing time  | event time and watermarks only; dedup keys         |
| Live market feed                            | external, excluded from comparisons                |
| LLM answers                                 | temperature 0; scores compared within a tolerance  |
| Iceberg snapshot IDs, file names and layout | compare table contents, not files                  |

`tests/acceptance/test_same_seed.py` runs `2-batch` for the same two dates on two empty platforms with the same seed, and asserts that `dim`, `fact` and `mart` hold the same rows. Another seed gives another `fact.payment`. Planned: a test that runs the chain, saves each boundary, reruns each stage alone on its saved input and asserts the outputs match.

### Logical date

The input is built. The DAG has the Airflow mapping below, but nothing schedules it yet. Catching up missed dates is planned.

- Each run processes one logical date, landed in `raw` once: a rerun of the same logical date leaves the same rows.
- The logical date is an input to the run, never read from the wall clock. The simulated date is the real date, because the ECB publishes only on real TARGET business days.
- Dates run in order. The simulator refuses to skip one, or to start the next while the last is not finished, so today a missed or failed date is run by hand first. The daily `p` run (P0 PR 15) will catch up missed dates itself, one day at a time.
- Airflow mapping: `batch_payments` uses `CronTriggerTimetable` at 00:00 UTC with `interval=timedelta(days=1)`, and passes the date of its `logical_date` to each step. Under `airflow dags test` that is the date given. A run triggered by hand without a date has no `logical_date`, so its first step fails: pass the day of data with `--logical-date`. In Airflow 3, `logical_date` always equals `data_interval_start`, and a bare `@daily` or cron string resolves to `CronTriggerTimetable` with a zero-width interval: the run at 00:00 on 14 December then has both set to 14 December, the run day, not the day of data. With a daily interval, that run's `data_interval_start` is 13 December. No scheduled run has proved this yet: the check is that a run triggered at 00:00 on 14 December processes logical date 13 December.

### State between runs

Built: `bake state` and its two backends. Planned: its use in CI, so `p` still starts from the seed on every deploy.

- The state is the same set of volumes as the stage handoff. Flink and Debezium will read only new changes from the restored database (snapshot mode `no_data`, P2), so old rows are not re-emitted.
- `bake state push --label L` stops the core and saves its volumes as one file, `state-<env>-<number>-<label>.tar.gz`. It keeps the newest 3 and deletes the older ones.
- `bake state pull` checks the newest snapshot and replaces the volumes with it. It refuses while the project has containers. With no snapshot, the next run starts from the seed.
- `bake state list` shows the snapshots. `bake state rollback --yes` deletes the newest one, so the next `pull` restores the one before it. `bake state reset --yes` deletes them all.
- A snapshot remembers its Compose project. `push` and `pull` refuse one from another project unless you pass `--any-project`.
- `STATE_BACKEND` picks where the snapshots live. `local`, the default, is a folder on this computer: `STATE_DIR`, or `.state/<env>/` when it is empty, which `bake clean` keeps. `github-release` uses the assets of one `state` release in the repo that `GITHUB_REPOSITORY` names, with the asset `bake-state.lock` as its lock. It needs `contents: write`, and has been tested only against a stand-in for `gh`, never against GitHub.
- Planned: a `p` run pulls its state, catches up any missed logical dates, runs its own and pushes the state back. Only `p` will keep state as a release asset ([ADR 0003](../adr/0003-ephemeral-ci-platform-with-p-only-state.md)), so with a rollback a bad run (from `main` or a `deploy-p` PR) never forces a rebuild from the seed.
- Planned size cap: rolling window of detailed data (for example 90 logical dates, set from P1's measurement), `fact` and `dim` aggregates kept, Iceberg snapshot expiry and compaction before saving.

## Images

Built: the pin files, their env files, the guard and the Renovate config. Planned: the mirror and the archived-repo check (P0 PR 12). Until the mirror exists `IMAGE_REGISTRY` is empty in every workflow, so CI pulls from upstream. Renovate reads its config from the default branch.

- Each component leaf pins its own images as `name:tag@digest` in its own pin file (the object store's is `data-platform/undercurrents/platform/object-store/src/object_store/images.yaml`, the site's `data-platform/consumer/site/images.yaml`, and the root's `images.yaml` holds the BusyBox image of `bake handoff`); the batch ingestion leaf's `images.yaml` also pins the jars its Spark job loads, each by its SHA-256, and downloads them to the gitignored `.jars/` in the leaf (`SPARK_JARS_DIR` sets another folder). Each PR adds only the images its own components start. The leaf's `up` writes a gitignored env file from its pin file before it starts Compose, so local runs and CI pull the same digests. The site leaf starts no Compose service: it names its Node image with `docker run`, from its pin file and `IMAGE_REGISTRY`. Each image is named `<IMAGE_REGISTRY>/<repository>:<tag>@<digest>`; an empty `IMAGE_REGISTRY` names the pinned upstream refs, for use before the mirror exists.
- Each leaf's tests run a guard over the leaf's own folder: it fails on a Compose service with a hard-coded image or an `IMAGE_*` variable the leaf's pin file does not define. The pin code is shared, in `platform_kit.images`.
- Planned: a mirror job copies each image, all architectures, to public GHCR with `crane copy`, keeping the upstream path and digest. It pulls from Docker Hub anonymously and only for digests not yet on GHCR, so a Renovate bump is a handful of pulls, well under the 100 per 6 hours. It collects the pins from every leaf's pin file, and runs when a pin file changes and weekly. Every other job pulls from GHCR with `GITHUB_TOKEN`; a pulled upstream tag or a Docker Hub limit cannot break the daily run.
- The images total more than the 10 GB Actions cache, so each job pulls only the images it starts. A step that deletes the runner's preinstalled toolchains is planned.
- Image-heavy jobs run on `ubuntu-24.04-arm`, pinned (same architecture as the Mac, 46 GB free before cleanup). `ubuntu-latest` is 26.04 with Docker 29, whose containerd image store roughly doubles image disk; moving to 26.04 needs the storage driver set. Light jobs stay on x86: lint is pinned to `ubuntu-26.04`, and `test.yml`'s Linux leg uses `ubuntu-latest`.
- Renovate bumps digests and patch tags in one batched weekly PR against `develop` (a custom regex manager over every leaf's pin file, in the bake-managed `.github/renovate.json5`) and the runner label (its `github-runners` datasource). A minor or major tag waits for a tick on the Dependency Dashboard, since it can break the proven version matrix. `bake update` owns every other version, so Renovate's other managers are off.
- Dead dependencies: Renovate's `abandonments:recommended` preset lists packages with no release for a year, and a weekly `bake check-archived-repos` (planned) looks up the GitHub repo behind each upstream image and opens a `.tracker/` issue for each archived one. Renovate alone misses images outside Docker Hub, and a repo archived soon after its last release.

## Swappable components

Built: the object store seam and its contract tests, with RustFS as the only option. Planned: the SeaweedFS backup and the compat job (P0 PR 13).

Any component can die (MinIO's community edition did), so each is swappable from day one ([ADR 0007](../adr/0007-swappable-components-behind-protocol-seams.md)).

- Components meet through standard protocols, never product-specific features: S3, Iceberg REST, the Kafka protocol, JDBC, OTLP. A product-specific feature is allowed only behind that component's adapter, and the README lists it as migration debt.
- One setting picks the option, for example `OBJECT_STORE=rustfs` (`seaweedfs` is planned): its Compose service, config fragment and adapter steps.
- One conformance test per protocol runs against every option. For S3: buckets, conditional writes (Terraform locking), STS, a Polaris write and read. It runs as the component leaf's tests, through `bake foreach test`.
- One primary option runs the daily chain and is the only one that produces fixtures. Backups will run in a compat job weekly and on PRs that touch the platform.
- Backups: the object store in P0 (SeaweedFS; if its STS fails conformance, it stays on static keys and the README says so). Each other component's backup is decided at its phase start: catalog in P1 (Lakekeeper a likely candidate), schema registry in P2. The rest keep the protocol seam with no second option until there is a reason.

## Environments and CI

`ci.yml` calls `e2e.yml` on every PR. It needs no secrets, and its jobs run on `ubuntu-24.04-arm`, for at most 60 minutes each. A failed job does not stop the others:

| Job           | Runs                                                                                                             |
| ------------- | ---------------------------------------------------------------------------------------------------------------- |
| `e2e`         | `tests/e2e/`: the chain for two dates, by Airflow, a stage that fails, the stage handoffs, `state` and `measure` |
| `four-days`   | `tests/acceptance/test_four_days.py`: four dates, with the state saved, deleted and restored after the second    |
| `same-seed`   | `tests/acceptance/test_same_seed.py` (see "Determinism")                                                         |
| `memory`      | `tests/acceptance/test_memory.py`: both stages under the memory budget                                           |
| `repo-checks` | every other file directly in `tests/acceptance/`                                                                 |
| `chain`       | the dbt leaf's chain tests, on Trino and the catalog                                                             |

Each job uploads its container logs and `bake measure` reports as `diagnostics-<name>`, kept for 7 days, with the logins masked, and writes a summary table. No deploy waits for `e2e.yml`. The root `bake test` skips `tests/e2e/` and `tests/acceptance/`, which need Docker. `p`'s state in a deploy and the daily schedule are planned (P0 PR 15).

Every deploy is a staged run of one logical date into one environment, ending in that environment's site on Pages. `deploy-env.yml` (`workflow_call` only) deploys one environment, with inputs `env`, `logical_date`, `lock_owner`, `release_lock` and `require_approval`. Its jobs, in order:

1. `lock` takes the environment lock through zerv's `shared-lock.yml`, keyed by the env, with the wait timeout 0: when another owner holds it, the deploy fails at once and names the holder.
2. One job per stage, `stage-2-batch` then `stage-5-site`, on `ubuntu-24.04-arm`: `bake handoff load` from the previous stage's artifact (none for the first stage), `bake e2e <stage> --logical-date D`, `bake handoff save`, upload. Each stage but the last uploads `state-<env>-<stage>` with 1-day retention. The last uploads `state-<env>-final` with 7-day retention instead, plus the built site as `site-<env>` with 1-day retention. A new stage needs a new job.
3. `approve` waits for a reviewer of the `<env>-approval` GitHub Environment when the caller sets `require_approval`, and is skipped otherwise.
4. `publish` downloads `site-<env>` and runs `bake publish-site`, after `approve` succeeds or is skipped, never after a failed stage.
5. `release-lock` releases the lock through zerv's `shared-unlock.yml` when the caller sets `release_lock`, whatever happened before it, and leaves alone a lock another owner holds.

- The stage jobs and `publish` run in the GitHub Environment named after the env, which has no reviewer. Only a PR's `deploy-p` sets `require_approval`, so it waits once, after the last stage and before the public site changes; a `main` deploy of `p` waits for nobody. Each sets `COMPOSE_PROJECT_NAME=dpbox-<env>`, and every artifact name carries the env, so deploys of different envs in one run never collide.
- A PR deploys through `ci.yml`: one job per label, `deploy-d`, `deploy-n` and `deploy-p` (a job-level `if` cannot read a matrix), each after `check-deploy-env-labels` and `logical-date`, with no status function in its condition, so a failure of either skips the deploy. None waits for `e2e`, which runs beside them: a deploy takes about 7 minutes, and behind `e2e` the site was ready only after 41. `p` is guarded by the approval in `p-approval`, which `publish` waits for, not by `e2e`. The PR owns the lock as `refs/pull/<number>/merge` and keeps it across pushes; `pr-unlock.yml` releases it when the PR closes or loses the label.
- A push to `main` deploys through `cd.yml`'s `deploy`, which runs only on `refs/heads/main` (`workflow_dispatch` can name any branch): one matrix over `d`, `n` and `p` with `fail-fast: false`, owning the lock as the commit SHA and releasing it at the end. It runs beside `cd.yml`'s other jobs without waiting for them. When a PR holds an env's lock, that env fails at once and the others go on; to recover, remove the PR's label, which releases its lock, and rerun the failed job.
- The logical date is computed once per caller, as yesterday in UTC, by `logical-date.yml`, which `ci.yml` and `cd.yml` both call, and reaches every stage as input. It is the deploy's one wall-clock read.
- `ci.yml` does not run on label events. Its `check-deploy-env-labels` job reads the PR's `deploy-` labels when it runs, through zerv's `shared-check-pr-labels-with-prefix.yml`, so a new label takes effect on the next push or a rerun of the PR's CI. Every push to a labelled PR redeploys.
- Every deploy step is safe to interrupt and to repeat: the lock is owned by the PR or the commit, publishing is one leased push, and artifacts are written whole.
- Jobs with `contents: write`: `lock`, `publish` and `release-lock` in `deploy-env.yml`, their callers in `ci.yml` and `cd.yml`, and `pr-unlock.yml`'s `unlock`; bake's managed `tag-pre-release` (in `ci.yml`), `semantic-release` and `create-version-prefix-tags` (in `cd.yml`) keep theirs.
- The `d`, `n` and `p` GitHub Environments, the `p-approval` Environment with its required reviewer, and Pages serving from the `gh-pages` branch are set up by hand until PR 18 builds them.

Conventions from bakefile and gcp-landing-zone (zerv shared workflows). The environment codes are `d`, `n` and `p`, not dev, staging and prod: `d` runs PR code, `n` the milestone candidate, and `p` is production, the public site.

| Env | Data                                                                                     | Runs                                                                                                 | Site                         |
| --- | ---------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------- | ---------------------------- |
| `d` | masked from `p` on every deploy (`--scale 0.1`), final state as a 7-day Actions artifact | PR code, small volume, no AI stage                                                                   | `/data-platform-in-a-box/d/` |
| `n` | replicated from `p` on every deploy (`--scale 1`), 7-day Actions artifact                | milestone candidate, all stages, write-audit-publish; `stg`, `dim`, `fact` compared with `p`'s       | `/data-platform-in-a-box/n/` |
| `p` | persistent release-asset snapshot, always protected; the simulator writes here           | milestone code on `main`; a PR deploy waits for approval in `p-approval`, which holds the Claude key | `/data-platform-in-a-box/`   |

- `p` and `n` sit inside the sensitive data boundary; `d` sits outside it.
- The Data column of the table is planned: today every deploy starts from the seed. `d` and `n` do so until stage 0 exists, `p` until a workflow uses `bake state`.
- The site's path is the repo's Pages prefix, `/data-platform-in-a-box/` (`site_base_prefix` in the root `bakefile.py`), plus the env's `site_folder`. Pages allows one custom domain per repo, so a custom domain later keeps a folder per env and sets the prefix to `/`.
- The env set is bakelib's `GcpLandingZoneEnv` preset, used as is. It ranks `d` lowest, so an unset `ENV` runs as `d`, locally with the local backend.
- The root and the leaves that read `ENV` take the shape of run-abc's service leaves: a `Base…` bakebook with everything shared, `…D`, `…N` and `…P` subclasses that differ only in `env` and their per-environment fields, grouped in an `EnvBakebooks[Base…]` with attributes `d`, `n` and `p`, and the module's `bakebook` chosen by the group's `get()`. A group of only `d`, `n` and `p` refuses any other `ENV` at load, the preset's other codes included, naming the three. Each leaf keeps its own group, so it still moves to its own repo unchanged.
- A per-environment value is a field, not a branch on the env: `site_folder` (`d`, `n`, or empty for `p`) on the root and the site leaf so far, and P1's scale and refresh kind next. `GcpLandingZoneEnv("d") == "d"` is false, so code that needs the plain code uses `str(env)`, as `platform_kit.compose.env_code` does for the naming functions.
- Pages uses the `gh-pages` branch deploy mode so `d/` and `n/` can live beside the root.
- `gh-pages` is one orphan commit. Each deploy replaces only its env's folder (the root for `p`, keeping `d/` and `n/`), writes `.nojekyll` (Jekyll would drop Astro's `_astro/`), and force-pushes that branch alone with a lease on the commit it read. When the push fails and the branch has moved, another deploy got in between, so it reads the branch again and retries, up to 3 attempts. The publisher is `scripts/bakefile/pages.py` (P0 PR 16; the root for `p` from PR 10), called by the root `bake publish-site`.
- `ZervFlowGitHubSettingsSpace` writes `.github/settings.yml`. The GitHub Settings app applies that file from `main`, once it is there and the app is installed. The merge settings and the labels are in it; the rest of this list is planned for PR 18.
    - bakefile fills in the merge settings and the labels its workflow jobs use. The `deploy-` labels are hand-written in the file's `labels` block.
    - The `main` and `develop` rulesets with required checks will be hand-written in its `rulesets` block. The Space's own rulesets apply only with deploy events, cover only the default branch and release tags, and cannot require checks.
    - The `d`, `n`, `p` and `p-approval` environments and the reviewer on `p-approval` will be hand-written in its `repo` block. The app deletes every environment the file leaves out, so the block must also list `github-pages`.
    - Pages mode is the one setting the app does not cover, so PR 18 needs a step of its own for it.

### Branches and deploys

The branch model is in use from P0 PR 01; deploys from P0 PR 10.

- `main` holds only milestones. `develop` branches from `main`, features branch from `develop` and squash-merge into it. At a milestone, `develop` squash-merges into `main`, is deleted, and is recreated from `main`, so the two never need syncing.
- A milestone is a phase cut line (P0 to P4), one squash commit and one release on `main`. A phase split into two specs may add a sub-milestone.
- Every branch opens a PR at once, so CI runs on it. A `deploy-d`, `deploy-n` or `deploy-p` label deploys that PR's code to the environment and holds its environment lock until the PR closes or loses the label. A push to `main` deploys `d`, `n` and `p` (see "Environments and CI").
- `deploy-p` speeds up the early work and is removed once things settle; `deploy-d` and `deploy-n` stay.

### Secrets

Built in P0 PR 10 (the secrets list); the first job that reads a secret wires it up.

- P0 needs no secrets: images are pulled anonymously and jobs use `GITHUB_TOKEN`. A person who clones the repo runs `bake up`, `bake e2e` and the tests with no secret and no Bitwarden setup.
- The committed root `fnox.toml` names every secret the repo will need, each with a `description` and `if_missing = "ignore"`, so a missing value never fails a run: `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` (a Docker Hub login for the image mirror, only if anonymous pulls are ever rate-limited) and `ANTHROPIC_API_KEY` (P4's Claude baseline, by manual dispatch in the `p` Environment).
- Its two providers point at the owner's Bitwarden Secrets Manager: `bw-ci` (project `ci`) and `bw-p` (the `p` Environment's own project). Bitwarden stays the one place the owner's values live; GitHub will only ever hold the seed secret `FNOX_BWS_ACCESS_TOKEN`, as a repo secret for `ci` and a `p` Environment secret for `p`'s project.
- A cloner supplies a value by exporting its env var, or by pointing the same name at their own vault in `fnox.local.toml`, which the managed `.gitignore`'s `*.local.toml` already ignores.
- Code reads secrets only as plain env vars; nothing outside `fnox.toml` knows about fnox or Bitwarden. bakefile already ships the Bitwarden support (`FnoxSpace` in bakelib), which the root bakebook takes on when a job first reads a secret, together with the seed secret in GitHub.

### Environment data

Built in P1 (stage 0 and the replicator) and P3 (the masker). Until then `d` and `n` start from the seed.

`p`'s data is treated as real (card numbers, names, emails in the OLTP), as in a real business. `n` sits inside the sensitive data boundary with real data; `d` sits outside it with masked data ([ADR 0005](../adr/0005-n-replicated-d-masked-from-p.md)). Both get their data by environment refresh.

- Only sources are copied: the OLTP history and the `raw` tables. Everything downstream (`stg`, `dim`, `fact`, `mart`, model) is rebuilt by the environment's own pipelines, which also tests them. No file-level copy, so Iceberg paths never point across environments.
- Stage 0 (env data): the `n` or `d` job restores `p`'s snapshot into a second, read-only object store and Postgres (the "production account"), runs the replicator or masker into its own empty stores, stops the read-only copy, then runs the normal stages. The `d` and `n` jobs run in parallel: both read `p`, neither waits on the other.
- In `n` and `d`, stage 1 has no simulator: the latest logical date's OLTP writes from `p` are replayed into the environment's Postgres, so Debezium and Flink see real traffic.
- The first `n` and `d` runs rebuild everything from the copied `raw` with a full refresh; P1 measures that time.

Replicator (`p` to `n`): a faithful copy, unmasked.

Masker (`p` to `d`):

- Driven by the data contracts: the fields marked PII decide the method per column, so masking follows the governance metadata instead of a separate list.
- Same schema, joins intact: card numbers get deterministic tokenization (same card, same token, so joins and fraud features still work); names and emails get seeded Faker values; amounts and timestamps stay real so fraud patterns survive.
- Sampling keeps whole customers with all their cards and payments (referential integrity).
- Boundary test: after masking, scan `d` for any of `p`'s raw card numbers or emails; a hit fails the run.

### Scale and stress runs

Built in P1 (`--scale`) and P2 (`--rate`, the stress run and the scale page).

The replicator and masker take two knobs, kept at demo scale:

| Knob      | Does                                                                                 | Exercises                                  |
| --------- | ------------------------------------------------------------------------------------ | ------------------------------------------ |
| `--scale` | `0.1` samples, `1` copies, `5` amplifies                                             | batch: Spark, dbt, Trino, compaction       |
| `--rate`  | replays the day's OLTP writes at N events per second instead of loading them at once | streaming: Debezium, Kafka, Flink, scoring |

- Amplifying clones each customer N times with IDs derived from the original ID and the clone number, and seeded time jitter within the same day. Cards, merchants and fraud labels come along, so fraud patterns stay realistic. In `d` it runs after masking. Seeded, so a scaled run stays deterministic.
- Stress run: manual dispatch into `n` with for example `--scale 5 --rate 2000`, comparison with `p` turned off. Not on the daily schedule.
- Measured: stage time and peak memory against the 8 GB target, Kafka consumer lag, Flink backpressure, event-to-alert latency, Iceberg commit time and small-file count before and after compaction.
- A scale page on the site plots scale against time and latency. Caps keep a run within one standard runner's memory and disk; hitting a cap is a result too, showing where single-node stops.

### Triggers

The first table is what runs today, the second is planned.

Only `ci.yml` (PR opened, pushed or reopened, manual dispatch) and `cd.yml` (push to `main`, manual dispatch, and the planned schedules) start work; every other workflow is `workflow_call` only and runs as one of their jobs. The exceptions keep their own trigger: `semantic-pull-request.yml` (the PR title), `security.yml` (managed by bakefile), `long-run.yml` (weekly and manual dispatch, below) and `pr-unlock.yml`, which releases a PR's environment locks through zerv's `shared-pr-unlock.yml` when the PR closes or loses a `deploy-` label. CI cancels a superseded run, at any point of its deploy; CD never cancels. `ci.yml` has no `labeled` trigger, so adding a label never restarts CI: a label takes effect on the next push or a rerun of the PR's CI. A manual run of `ci.yml` has no PR and so no labels: it runs the checks, and tags and deploys nothing.

| Trigger today                              | Runs                                                                                                                                      |
| ------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------- |
| PR, no label                               | `lint`, `test`, `foreach-lint`, `foreach-test` and `e2e`                                                                                  |
| `pre-release` label                        | zerv pre-release version and tag                                                                                                          |
| `deploy-d` / `deploy-n` / `deploy-p` label | staged deploy of the PR's code into that env, holding its environment lock until the PR closes or is unlabelled                           |
| push to `main` (a milestone)               | `test`, `lint`, `foreach-lint`, `foreach-test` and `e2e`; semantic-release version, deploy `d`, `n`, `p`, which does not wait for `e2e`   |
| weekly schedule, Monday 02:23 UTC          | `long-run.yml`: 10 logical dates in one job of at most 240 minutes, with the numbers of each day in the artifact `days`, kept for 30 days |
| manual dispatch of `long-run.yml`          | the same for `days` logical dates, 1 to 30, 30 by default                                                                                 |

GitHub offers the schedule and the manual dispatch of `long-run.yml` only once the file is on the default branch. The job log gets one line as each day ends. The run stops at the first day over 420 s or over the state archive limit, 18 MB plus 2.4 MB a day of the run (42 MB for 10 days, 90 MB for 30), and each `bake` command has 10 minutes. From 10 days on it also checks that the last five days average at most 1.5 times days 3 to 7 (3 to 5 in a 10-day run).

| Planned trigger                     | Runs                                                                                                                                    |
| ----------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| PR, no label                        | each changed stage alone on its fixture (path filters), the mirror if a pin file changed, the compat run if the PR touches the platform |
| `pre-release` label, push to `main` | GHCR images                                                                                                                             |
| daily schedule                      | `p`'s next logical date on `main`'s code, state snapshot, site                                                                          |
| manual dispatch                     | the Claude baseline and stress runs (`scale`, `rate` inputs)                                                                            |
| weekly schedule                     | compat run of backup options, dead-dependency check, image mirror catch-up                                                              |

GitHub disables scheduled workflows after 60 days without repo activity; accepted, the site shows the last run date.

[adr-0008]: ../adr/0008-astro-duckdb-wasm-observable-plot-site.md
