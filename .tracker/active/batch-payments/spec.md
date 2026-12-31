# Batch payments on the real chain

Status: ready-for-agent

The first big milestone. The owner approved the goal, the scope and the order on 2026-12-30. That approval is the one grilling for the whole milestone: a builder works from a ticket and this spec, and asks the owner nothing. A question that comes up is written under the ticket's `## Comments` with a recommendation, and work goes on with that recommendation.

## Goal

One command runs one logical date of card payments from source to page: a Go simulator writes payments to Postgres, Spark lands them and the ECB rates in Iceberg through Polaris, dbt on Trino builds card and merchant history, `fact.payment` and one `mart` table, and the site shows the numbers.

**In:** the simulator, Postgres, Polaris with scoped credentials, Spark over JDBC, the ECB rates, Trino, dbt, the state store, `bake measure`, the page, the CI job that runs it all, a 30-day run, and Airflow if it fits.

**Out:** streaming (Kafka, Debezium, Flink), Terraform, the backup object store, the image mirror, GitHub settings (except `.github/settings.yml`, which the owner asked for separately), the daily schedule, `v0.1.0`, `fact.settlement`, refunds, fraud labels, fixtures from `p`, stage 0, write-audit-publish, `int.quarantine__ecb_fx_rates`, DuckDB-WASM and charts on the page.

## Done checks

Every check runs with `d` settings, in a Compose project of its own, from empty volumes. The four logical dates are 2026-01-01 (Thursday, a TARGET holiday), 01-02 (Friday), 01-03 (Saturday) and 01-04 (Sunday). Changing a number marked "Fixed" needs the owner.

| Id  | Check                                                                                                                                                                                                                | Command that decides it                                                                                                             | Numbers                                                                                                                                                                                                                                              |
| --- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| D1  | From empty, the four dates run in a row, with the state pushed, every volume deleted and the state pulled between day 2 and day 3. Trino then shows four payment dates.                                              | `uv run pytest tests/acceptance/test_four_days.py`                                                                                  | 4 dates, 1,000 payments each. Fixed                                                                                                                                                                                                                  |
| D2  | For each date and currency, the row count and `sum(amount)` are equal in Postgres, `raw.oltp_payments` and `fact.payment`. Running 2026-01-04 again changes no table's content hash.                                 | same file                                                                                                                           | difference 0. Fixed                                                                                                                                                                                                                                  |
| D3  | Two fresh runs of 2026-01-01 and 01-02 with the same seed give the same content hash for every table in `dim`, `fact` and `mart`. A third run of 2026-01-01 with another seed gives another hash for `fact.payment`. | `uv run pytest tests/acceptance/test_same_seed.py`                                                                                  | difference 0. Fixed                                                                                                                                                                                                                                  |
| D4  | `dbt build` passes with the tests listed under "dbt tests". After day 4, `dim.card` and `dim.merchant` each hold exactly 3 closed rows. Rates used: 01-01 uses 2025-12-31; 01-02, 01-03 and 01-04 use 2026-01-02.    | `test_four_days.py`                                                                                                                 | Fixed                                                                                                                                                                                                                                                |
| D5  | The numbers in the built HTML equal a Trino query on `mart.payment_daily`, and every absolute link starts with the environment's base path.                                                                          | `test_four_days.py`                                                                                                                 | difference 0. Fixed                                                                                                                                                                                                                                  |
| D6  | Each stage's peak memory, summed over the project's containers, is under the limit.                                                                                                                                  | `uv run pytest tests/acceptance/test_memory.py` (calls `bake measure`)                                                              | 7,000,000,000 bytes. Fixed                                                                                                                                                                                                                           |
| D7  | A run of up to 30 days (from 2026-01-01) keeps state and time bounded: 10 days weekly, 30 by hand. A day's time covers `bake state pull`, `bake e2e` and `bake state push`, starting with no volumes.                | `uv run pytest tests/acceptance/long/test_thirty_days.py`, in CI only, with `LONG_RUN_DAYS` days                                    | each day's state archive at most 18,000,000 bytes plus 2,400,000 a day of the run (90,000,000 for 30 days); each day at most 300 s; from 10 days on, mean of the last 5 days at most 1.5 times the mean of days 3 to 7 (days 3 to 5 in a 10-day run) |
| D8  | No hello code is left.                                                                                                                                                                                               | `uv run pytest tests/acceptance/test_no_hello.py` (`git grep -i hello` over `data-platform/`, `scripts/`, `.github/`, `tests/e2e/`) | 0 matches. Fixed                                                                                                                                                                                                                                     |
| D9  | CI is green: `lint`, `test`, `foreach-lint`, `foreach-test` and `e2e`. `long-run` runs weekly and by hand, not on pull requests (D7). No workflow of the milestone uses a secret other than `GITHUB_TOKEN`.          | `gh pr checks <PR>`; `uv run pytest tests/test_workflows.py`                                                                        |                                                                                                                                                                                                                                                      |

A content hash is the SHA-256 of a table's rows as sorted JSON lines, with every column except `_loaded_at`.

`tests/acceptance/` belongs to ticket 01. Any later change to it needs a reviewer, not the builder, to write the reason in the changing ticket's `## Comments`.

## Terms

- "Payment", never "transaction". Later topics are `pay.cdc.payments.v1` and `pay.cdc.payments.v1.dlq`.
- The reporting currency is the euro, in columns named `amount_eur`.
- `dpbox` names only things on the computer: Compose projects and temp folders. Public things carry the repo's full name, `data-platform-in-a-box`.
- The payments belong to "the business", business unit `pay` (payments). The glossary defines it. No company name; if one is ever needed, it is `dpbox`.
- "Simulator" is a glossary term, added by ticket 13. Every other domain word is in `GLOSSARY.md` already.

## Contracts

Lanes build against these. A builder who must change one edits this section in the same commit, adds a line to "Further Notes", and names the tickets it affects.

### Folders and Compose services

| Leaf                                                          | Kind            | Package        | Compose service                        | Volume          |
| ------------------------------------------------------------- | --------------- | -------------- | -------------------------------------- | --------------- |
| `data-platform/undercurrents/platform/platform-kit/` (new)    | library         | `platform_kit` | none                                   | none            |
| `data-platform/undercurrents/platform/object-store/` (exists) | core            | `object_store` | `store`                                | `store-data`    |
| `data-platform/undercurrents/platform/postgres/` (new)        | core            | `postgres`     | `postgres`                             | `postgres-data` |
| `data-platform/undercurrents/platform/polaris/` (new)         | core            | `polaris`      | `polaris-bootstrap` (exits), `polaris` | none            |
| `data-platform/undercurrents/platform/trino/` (new)           | job             | `trino_engine` | `trino`                                | none            |
| `data-platform/generation/payments-service/` (new)            | job, Go         | none           | `payments-simulator` (exits)           | none            |
| `data-platform/producer/1-ingestion/batch-ingest/` (exists)   | job             | `batch_ingest` | `spark` (exits)                        | none            |
| `data-platform/producer/2-transformation/dbt/` (new)          | job             | none           | none, runs in the leaf's environment   | none            |
| `data-platform/consumer/site/` (exists)                       | job, TypeScript | none           | as today                               | none            |

- Each leaf owns its `compose.yaml`. All of them run in the one Compose project, on the network `<project>_default`. `depends_on` does not cross Compose files, so order comes from `CORE_LEAVES`: object store, postgres, polaris.
- Every published port binds to `127.0.0.1` on a free port, as the store does now.
- Only `store-data` and `postgres-data` hold state. A cache is never a Docker volume, because `bake handoff` carries every volume of the project: caches are gitignored folders in the leaf.
- In-network addresses: `store:9000`, `postgres:5432`, `polaris:8181`, `trino:8080`.

### Versions and pins

- Images: each leaf's `images.yaml`, as `name:tag@sha256:digest`. Copy the refs from `origin/backup/p0-foundations:undercurrents/platform/images.yaml`: `postgres` 18.7, `polaris` 1.9.1, `polaris-admin-tool` 1.9.1, `rustfs/rc` v0.1.38, `apache/spark` 4.1.4-java21-python3, `trino` 484. RustFS stays at the 1.1.0 already on `autopilot`. The Go image is `golang` 1.27.5; ticket 13 looks up its digest.
- Jars: `jars:` in batch-ingest's `images.yaml`, each with Maven coordinates and a SHA-256: `iceberg-spark-runtime-4.1_2.13` 1.12.0, `iceberg-aws-bundle` 1.12.0, `org.postgresql:postgresql` 42.7.15.
- Python: each leaf's `uv.lock`. dbt leaf: `dbt-core` 1.12.8, `dbt-trino` 1.12.0, `dbt-duckdb` 1.12.0, on Python 3.14.
- Go: `go.mod` and `go.sum` in the payments-service leaf. The one library is `github.com/jackc/pgx/v5` 5.14.1.

### Names, users and grants

`platform.yaml` moves to platform-kit and holds the buckets (`raw`, `int`, `stg`, `dim`, `fact`, `mart`, `exp-site`), the catalog `pay`, the six namespaces and these principals. A namespace's location is its bucket: `s3://bkt-<env>-pay-<namespace>-k3f9/`.

| Name          | Where    | May                                                                           |
| ------------- | -------- | ----------------------------------------------------------------------------- |
| `sa-spark`    | Polaris  | write `raw`: create, insert and read, without `TABLE_DROP`                    |
| `sa-dbt`      | Polaris  | write `int`, `stg`, `dim`, `fact`, `mart`, including `TABLE_DROP`; read `raw` |
| `sa-trino`    | Polaris  | read `dim`, `fact`, `mart`                                                    |
| `sa-polaris`  | store    | assume the role that vends table credentials, on the six catalog buckets      |
| `sa-spark`    | store    | read and write `ecb/*` in the `raw` bucket, nothing else                      |
| `sa-site`     | store    | read and write the `exp-site` bucket                                          |
| `sa_polaris`  | Postgres | own database `polaris`                                                        |
| `sa_payments` | Postgres | own database `payments`                                                       |
| `sa_spark`    | Postgres | `SELECT` on every table of database `payments`                                |

Each Polaris principal may also list the namespaces of `pay`, which shows only their names.

- Secrets are fixed local throwaways, `<name>-local-secret`, as the first attempt had: no GitHub secret, no file carried between stages.
- The catalog has these properties: `polaris.config.namespace-custom-location.enabled=true` and `polaris.config.drop-with-purge.enabled=true`. The second is needed: Trino's `DROP TABLE` asks Polaris to purge, Polaris refuses a purge by default, and a dbt snapshot drops its staging table on every run ([Trino 484 source](https://github.com/trinodb/trino/blob/484/plugin/trino-iceberg/src/main/java/io/trino/plugin/iceberg/catalog/rest/TrinoRestCatalog.java), [Polaris 1.9.1 source](https://github.com/apache/polaris/blob/apache-polaris-1.9.1/polaris-core/src/main/java/org/apache/polaris/core/config/FeatureConfiguration.java)).
- Trino has one catalog credential, so its principal is chosen at start: `sa-dbt` in `2-batch`, `sa-trino` in `5-site`. Trino's catalog is named `pay` too, from `pay.properties`.

### Root commands

Existing commands keep their behaviour. New ones:

| Command                                                                      | Does                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| ---------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `bake query trino --sql SQL... --out FILE [--principal sa-dbt]`              | Runs each `--sql` in order and writes a JSON list, one `{"columns": [...], "rows": [[...]]}` per statement. Decimals, dates and timestamps are strings, integers are numbers. Starts Trino if it is down, and stops it afterwards only then. A running Trino of the same principal is used and left running; one of another principal is left alone, and the command exits 1. One run at a time per Compose project. Needs the core up.                                                                   |
| `bake query postgres --sql SQL... --out FILE`                                | The same for database `payments`, as `sa_payments`.                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `bake measure STAGE --logical-date D --out FILE [--budget-bytes 7000000000]` | Runs `bake e2e STAGE --logical-date D` while sampling `docker stats` for the project. Writes `{"stage", "logical_date", "total_peak_bytes", "containers": {service: peak_bytes}, "duration_seconds", "longest_gap_seconds", "budget_bytes"}`. Exits 1 with no file when the stage ran over 15 s without a good sample. Exits 1 over budget, after writing the file. `service` is the Compose service name. Every service seen in a sample is listed. `total_peak_bytes` is the highest sum at one sample. |
| `bake state push --label D`                                                  | Runs `bake down`, saves the volumes, stores them as one snapshot, keeps the newest 3. Refuses when the newest snapshot belongs to another Compose project, unless `--any-project` is given, or cannot be restored.                                                                                                                                                                                                                                                                                        |
| `bake state pull`                                                            | Replaces the project's volumes with the newest snapshot. With none, says so and exits 0. Refuses when it belongs to another Compose project, unless `--any-project` is given.                                                                                                                                                                                                                                                                                                                             |
| `bake state list`, `bake state rollback`, `bake state reset`                 | `state list` prints each snapshot's file name; `state rollback` deletes the newest; `state reset` deletes all. The two deletes take `--yes`, and without it print what they would delete and exit 1; with nothing saved they say so and exit 0.                                                                                                                                                                                                                                                           |

Settings, each also an environment variable: `SIMULATOR_SEED` (default `42`), `ECB_SOURCE` (default the ECB data API; a file path in tests), `STATE_BACKEND` (`local` by default, or `github-release`), `STATE_DIR` (default `.state/<env>`, gitignored).

Snapshot file name: `state-<env>-<NNNNNN>-<label>.tar.gz`, where the number grows by one per push. The local backend keeps these files under `STATE_DIR`.

### Stages

`2-batch` runs these leaf commands in order. Spark has exited before Trino starts. Trino is stopped even when dbt fails.

1. payments-service: `simulate --logical-date D --seed N`
2. batch-ingest: `land-oltp --logical-date D --loaded-at T`
3. batch-ingest: `land-ecb --logical-date D --loaded-at T --source S`
4. trino: `up --principal sa-dbt`
5. dbt: `build-day --logical-date D --loaded-at T --trino-url URL`
6. payments-service: `finish-day --logical-date D`, only when `build-day` passed
7. trino: `down`

`5-site` runs trino `up --principal sa-trino`, site `export --trino-url http://trino:8080 --exp-bucket B --s3-endpoint E --network N`, trino `down`, then site `build` as today.

A leaf finds the Compose project the way the object store leaf does now (`COMPOSE_PROJECT_NAME`, else the worktree). The trino leaf also has `address` (prints `http://127.0.0.1:<port>`) and `query`, which `bake query` calls.

### Order of dates

The first logical date of an empty platform is any date from 2026-01-01 on. After that, `simulate` accepts the day after the last simulated one, or a day already simulated (which changes nothing and exits 0). Any other date exits 1 and names the expected one. While the last simulated day is not finished, a new date exits 1 and names that day as the one to rerun. `finish-day` sets `finished` after dbt built the day, without checking `raw` or the tables; it exits 0 when the day is already finished, and 1 when it is not simulated. As a second guard, `land-oltp` exits 1 when `simulated_day` lacks the date, or when a later day is simulated and `raw` has no rows for the date, since the daily copies could no longer be true.

### OLTP tables

Postgres database `payments`, schema `public`. Timestamps are `timestamptz(6)`, in UTC. Every column is `NOT NULL` unless marked.

| Table           | Columns                                                                                                                                                                                                                                                                                                                                                      |
| --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `customer`      | `customer_id text` PK, `country_code text`, `tz text`, `created_at timestamptz`, `updated_at timestamptz`                                                                                                                                                                                                                                                    |
| `card`          | `card_id text` PK, `customer_id text` FK, `brand text` (`visa`, `mastercard`), `last4 text`, `status text` (`active`, `blocked`), `created_at timestamptz`, `updated_at timestamptz`                                                                                                                                                                         |
| `merchant`      | `merchant_id text` PK, `name text`, `risk_category text` (`low`, `medium`, `high`), `country_code text`, `tz text`, `created_at timestamptz`, `updated_at timestamptz`                                                                                                                                                                                       |
| `payment`       | `payment_id text` PK, `card_id text` FK, `merchant_id text` FK, `amount numeric(12,2)` above 0, `currency text` (`EUR`, `USD`, `GBP`, `CHF`, `JPY`), `status text` (`approved`, `declined`), `decline_reason text` null (`card_blocked`, `insufficient_funds`; null exactly when `status` is `approved`), `created_at timestamptz`, `updated_at timestamptz` |
| `simulated_day` | `logical_date date` PK, `seed bigint`, `payment_count integer`, `finished boolean`                                                                                                                                                                                                                                                                           |

- Ids: `cus_000001`, `card_000001`, `mer_000001`, `pay_20260101_000001`.
- No full card number and no person's name or email is stored.

### Simulator

`payments-simulator --logical-date YYYY-MM-DD --seed N [--payments 1000]`, or `payments-simulator finish-day --logical-date YYYY-MM-DD`, with the connection string in `PAYMENTS_DSN`. The logical date is an input and the binary never reads the clock.

- Population, created with the first day at `2025-12-31T00:00:00Z`: 500 customers, 800 cards, 200 merchants, all cards `active`.
- Each later day changes exactly one card (`status` flips) and exactly one merchant (`risk_category` moves to another value), with `updated_at` at that day's `00:00:00Z`. The first day changes none. So after N days each history has N minus 1 closed rows.
- `--payments` payments per day, `created_at` in `[D 00:00, D+1 00:00)` UTC, `updated_at = created_at`. At least one payment falls exactly on `00:00:00Z`, on that day's changed merchant when there is one. All five currencies appear each day. JPY amounts are whole.
- A payment on a blocked card is `declined` with `card_blocked`. About 3 percent of the others are `declined` with `insufficient_funds`.
- One day is one transaction, `simulated_day` row included, with `finished` false.
- The same seed and the same dates give the same rows. Randomness is `math/rand/v2` PCG, seeded from the seed, the date and a stream name.

### ECB input and its weekend rule

- Source: `https://data-api.ecb.europa.eu/service/data/EXR/D.USD+GBP+CHF+JPY.EUR.SP00.A?startPeriod=<D minus 10 days>&endPeriod=<D>&format=csvdata`. Columns used: `CURRENCY`, `TIME_PERIOD`, `OBS_VALUE`. A value is units of the currency per 1 EUR.
- The response is stored as received at `ecb/_logical_date=D/exr.csv` in the `raw` bucket, after its rates pass the checks below: the stored file is never changed, so a bad one would fail every rerun. A redirect is refused. When that object exists, the job parses it and fetches nothing.
- `ECB_SOURCE` may be a file with the same columns and a wider range. The job keeps only rows from D minus 10 days to D.
- A day uses the latest rate dated on or before D. A weekend or TARGET holiday therefore uses the previous business day's. If any of the four currencies has no rate in the window, or lacks a date in the window that another has, the job stores nothing and exits 1.
- Recorded test file: `tests/fixtures/ecb/exr.csv`, 2025-12-22 to 2026-01-30. No test calls the network.

### Lakehouse tables

Catalog `pay`. Every table ends with `_logical_date date`, `_loaded_at timestamp(6) with time zone` and `_source varchar`. `timestamptz` below is Trino's `timestamp(6) with time zone`. Every table is Iceberg. `raw` tables are partitioned by `_logical_date`; the others are not partitioned.

| Table                                      | Key                                      | Columns (before the metadata ones)                                                                                                                                                                                                                                   | Written by   |
| ------------------------------------------ | ---------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------ |
| `raw.oltp_payments`                        | `payment_id`                             | the columns of `payment`, `amount decimal(12,2)`; rows with `created_at` on D                                                                                                                                                                                        | Spark        |
| `raw.oltp_cards`                           | `_logical_date`, `card_id`               | the columns of `card`; a full copy each day                                                                                                                                                                                                                          | Spark        |
| `raw.oltp_merchants`                       | `_logical_date`, `merchant_id`           | the columns of `merchant`; a full copy each day                                                                                                                                                                                                                      | Spark        |
| `raw.ecb_fx_rates`                         | `_logical_date`, `currency`, `rate_date` | `currency varchar`, `rate_date date`, `units_per_eur decimal(18,8)`                                                                                                                                                                                                  | Spark        |
| `stg.payment`                              | `payment_id`                             | as `raw.oltp_payments`                                                                                                                                                                                                                                               | dbt          |
| `stg.card`                                 | `card_id`, `updated_at`                  | as `raw.oltp_cards`; one row per version, `_logical_date` is the first day it was seen                                                                                                                                                                               | dbt          |
| `stg.merchant`                             | `merchant_id`, `updated_at`              | as `raw.oltp_merchants`, same rule                                                                                                                                                                                                                                   | dbt          |
| `stg.fx_rate`                              | `_logical_date`, `currency`              | `currency`, `units_per_eur`, `rate_date`: the rate that day uses. `EUR` is a row with `1` and the day's latest `rate_date`                                                                                                                                           | dbt          |
| `int.payment_fx_converted`                 | `payment_id`                             | `payment_id`, `amount_eur decimal(14,2)`, `units_per_eur`, `fx_rate_date date`                                                                                                                                                                                       | dbt          |
| `dim.card_history`, `dim.merchant_history` | `card_sk`, `merchant_sk`                 | dbt snapshots: the `stg` columns plus `<entity>_sk varchar`, `valid_from`, `valid_to` and `source_updated_at`, all three `timestamptz`                                                                                                                               | dbt snapshot |
| `dim.card`                                 | `card_sk`                                | `card_sk varchar`, `card_id`, `customer_id`, `brand`, `last4`, `status`, `valid_from timestamptz`, `valid_to timestamptz` null, `is_current boolean`                                                                                                                 | dbt          |
| `dim.merchant`                             | `merchant_sk`                            | `merchant_sk varchar`, `merchant_id`, `name`, `risk_category`, `country_code`, `tz`, `valid_from`, `valid_to` null, `is_current`                                                                                                                                     | dbt          |
| `fact.payment`                             | `payment_id`                             | `payment_id`, `payment_date date` (UTC day of `created_at`), `card_sk`, `merchant_sk`, `amount decimal(12,2)`, `currency`, `amount_eur decimal(14,2)`, `units_per_eur decimal(18,8)`, `fx_rate_date date`, `status`, `decline_reason` null, `created_at timestamptz` | dbt          |
| `mart.payment_daily`                       | `payment_date`, `risk_category`          | `payment_date date`, `risk_category varchar`, `payment_count bigint`, `approved_count bigint`, `declined_count bigint`, `amount_eur decimal(18,2)` (every attempt), `approved_amount_eur decimal(18,2)`                                                              | dbt          |

- `_source`: `postgres.payments.<table>` or `ecb.exr` in `raw`, and the model's name, such as `dbt.stg.payment`, elsewhere.
- `_logical_date` in `fact` and `mart` equals `payment_date`. In `dim` it is the UTC day of `valid_from`.
- `_loaded_at` in dbt tables is the run's `--loaded-at`.
- A `raw` load inserts a table's day only when the table has no row for that `_logical_date`. It never updates or deletes.
- A history interval is half open. A fact row joins where `valid_from <= created_at and (valid_to is null or created_at < valid_to)`.
- `amount_eur` is `round(cast(amount as double) / cast(units_per_eur as double), 2)` cast to `decimal(14,2)`. Trino and DuckDB divide decimals differently, and this form is meant to give one answer in both.

### dbt settings

- Target `trino` for the chain, target `fixture` (DuckDB, file `pay.duckdb`, time zone UTC) for tests. Models use only SQL that both run.
- `generate_schema_name` returns the folder's prefix unchanged. Every model is a `table`, with `on_table_exists: replace` and `views_enabled: false` ([dbt-trino settings](https://docs.getdbt.com/reference/resource-configs/trino-configs)).
- Snapshots use the timestamp strategy on `updated_at`, `hard_deletes: ignore`, [renamed meta columns](https://docs.getdbt.com/reference/resource-configs/snapshot_meta_column_names) (`dbt_scd_id` to `<entity>_sk`, `dbt_valid_from` to `valid_from`, `dbt_valid_to` to `valid_to`, `dbt_updated_at` to `source_updated_at`), and read from `stg` the latest version per entity up to the logical date being built. This strategy takes every date from `updated_at`, not from the clock, so a rerun changes nothing ([macro](https://github.com/dbt-labs/dbt-adapters/tree/main/dbt-adapters/src/dbt/include/global_project/macros/materializations/snapshots)).
- Override `trino__current_timestamp` to `current_timestamp(6)`, which the dbt-trino page asks for on Iceberg.
- `stg`, `dim` and `fact` models have an enforced contract, an owner in `meta`, a description, and a description per column. Snapshots cannot have a contract, so the two history tables have the rest.

### dbt tests

Unique and not-null on every key above. `accepted_values` on every column with a listed set. `relationships` from `fact.payment` to both dims. And one singular test each for: one `is_current` row per card and per merchant; no overlapping intervals; `fact.payment` has as many rows as `stg.payment`; `fx_rate_date <= payment_date`; the sums of `mart.payment_daily` equal those of `fact.payment`; every version in `stg.card` and `stg.merchant` up to the logical date is in `dim`.

### The page

`5-site` exports `mart.payment_daily` to `exp__payment_daily.parquet` in the `exp-site` bucket, and the build reads that file. The page shows the last logical date, the number of payments, the EUR total, and a table with one row per date and risk category. For tests, with plain numbers (no thousands separator, two decimals for money):

- `data-testid="last-logical-date"`, `data-testid="total-payments"`, `data-testid="total-amount-eur"`
- per row, `data-testid="risk-<payment_date>-<risk_category>"` with `data-payment-count` and `data-amount-eur`. `total-amount-eur` and `data-amount-eur` show the mart's `amount_eur` (every attempt), not `approved_amount_eur`.

The page says that the payments are synthetic and that EUR amounts use ECB reference rates, for information only.

## Choices no document settles

| Choice                                                                                                        | Why                                                                                                        | Undo                                                                  |
| ------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------- |
| The simulator is the first step of `2-batch`, not a stage 1                                                   | no new CI job until streaming needs one                                                                    | move one entry in `stages.py` to a new stage                          |
| One Postgres for Polaris and the payments, two databases                                                      | one container and one volume less                                                                          | second leaf in the same shape, move the database with `pg_dump`       |
| The OLTP travels as the Postgres volume, not a `pg_dump`                                                      | `bake handoff` already carries volumes                                                                     | add a dump step to `handoff save`                                     |
| No Compose profile per stage: a stage is its list of leaf commands                                            | each leaf starts its own services, so no shared file                                                       | add `profiles:` to the leaf Compose files                             |
| Shared code moves to a `platform-kit` leaf                                                                    | architecture says the pin code moves when a second component needs it                                      | move the modules back                                                 |
| Cards and merchants land as full daily copies, payments as the day's rows; typed columns, no payload column   | small tables, no change capture needed                                                                     | Flink replaces the writer; `stg` keeps one row per version either way |
| ECB data API as CSV instead of `eurofxref-*.xml`                                                              | one small request serves any past date; the daily XML has only the last day and the history file is 8.3 MB | swap the parser, keep the table                                       |
| dbt snapshots live in `dim.*_history`, with contract-bearing `dim.card` and `dim.merchant` on top             | `int` expires after 7 days, and a snapshot cannot carry a contract                                         | set the snapshots' schema to `int`                                    |
| Every dbt model is rebuilt in full each day                                                                   | simplest, and small at 30,000 rows                                                                         | make `stg.payment` and `fact.payment` incremental                     |
| `mart.payment_daily` has one row per date and merchant risk category, not one per date                        | it shows the merchant history at work, and a day's total is a plain sum                                    | drop `risk_category` from the key                                     |
| No customer, currency or date dimension, and customers are not landed                                         | nothing in the milestone reads them                                                                        | add one table to the list in `land-oltp` and one model                |
| dbt leaf on Python 3.14, using no other leaf's code                                                           | dbt packages list support up to 3.14, the repo is on 3.15                                                  | raise it when dbt supports 3.15                                       |
| dbt runs on the host against Trino's published port                                                           | no image to build                                                                                          | run it in a pinned Python image                                       |
| The page is plain HTML built from Parquet; no DuckDB-WASM or Plot yet                                         | D5 needs numbers in HTML                                                                                   | add them per ADR 0008                                                 |
| `bake query` is a new root command                                                                            | tests and people need one way to read both engines                                                         | delete the mixin                                                      |
| Same-seed check uses 2 dates, not 4                                                                           | keeps the file near 10 minutes, and day 2 already has a history change                                     | add dates to the list in the test                                     |
| The long run is a CI job of its own, weekly for 10 days and by hand for 30, never on a pull request or a push | it takes hours, and each push restarted it                                                                 | add a `pull_request` trigger to `long-run.yml`                        |
| Airflow runs as `airflow dags test` in its own Python leaf, opt-in                                            | no server, no Docker socket in a container, and dropping it breaks nothing                                 | replace with a Compose service                                        |

If ticket 08 shows that dbt snapshots do not work through Trino on Polaris, `dim.card` and `dim.merchant` are built from the versions in `stg` with `lead(updated_at)`. The columns stay the same and the two history tables go. Record it in "Further Notes".

If a stage cannot fit the memory limit, split `2-batch` into Spark and then Trino with dbt. They already run one after the other, so first lower the heap limits.

## Documents this changes

Ticket 22 makes these edits. Builders list what they learned under their ticket's `## Comments` and leave the documents alone, so no two lanes edit one file.

- `docs/reference/architecture.md`: Data (Spark over JDBC writes `raw.oltp_*` until Flink), Layout (new leaves, `platform-kit`, no stage profile), Platform config (Terraform core later), Naming and Data prefixes (`mart.payment_daily`, new tables, contract exception for snapshots, `sa-spark` writes `raw.oltp_*`), `bake` (new commands), Running end to end (`2-batch` steps), Determinism (test exists now), State (volumes, 3 snapshots), Images.
- `docs/reference/roadmap.md`: the P0 table (PRs 05 to 09, 11 and 14 are absorbed; 04 is skipped for now) and the P1 row.
- `docs/reference/bake.md`, `README.md`: the new commands and what runs today.
- `.tracker/backlog/platform-plan/p0/spec.md`: one grilling for the milestone replaces one per PR. `p0/prs/05` to `09`, `11` and `14` are deleted, absorbed here. `04`, `12`, `13`, `15`, `17` and `18` stay. `notes.md`: the settlement question is answered (not now).

## Owner decides

Only the owner changes an ADR or `CONTRIBUTING.md`. Work goes on without every one of these.

1. ADR 0004: "Fixtures arrive in P1 and the determinism test in P3" becomes "the determinism test runs since batch payments"; "one Compose profile" becomes "one list of leaf commands"; "PR 07 adds the first stage entry point and PR 14 measures" becomes done. Recommend: yes. Keep its 8 GB budget, with 7 GB as this milestone's own limit.
2. ADR 0006: "PR 04 creates the buckets" becomes "`bake up` creates them"; "The first table, `raw.hello`" becomes "`raw.oltp_payments`"; add that snapshots have no contract. Recommend: yes.
3. ADR 0001, 0003 and 0008: remove the "Not built yet" lines that this milestone builds. In 0008, say DuckDB-WASM and Plot are still to come. Recommend: yes.
4. ADR 0002: "Airflow starting in P1; P0 has no orchestrator" depends on ticket 23. Recommend: edit after ticket 23 is done or dropped.
5. `CONTRIBUTING.md`: the `tests/e2e/` line describes two hello dates; add `tests/acceptance/` and the rule that one file at a time runs locally. Recommend: yes.

## Dependency graph

```
01 acceptance tests ----------------------------------------------.
02 platform-kit > 03 leaf skeletons                               |
                    |                                             |
 lane A chain       +> 04 postgres > 05 polaris > 06 credentials  |
                    |                                |            |
                    |                                +> 07 trino > 08 snapshot proof --.
                    |                                |     |             |             |
                    |                                |     |             +> 10 measure |
                    |                                +> 09 land-oltp ----'             |
                    |                                |     +> 17 land-ecb -------------+> 19 join batch
                    |                                      |                           |       |
 lane B state       +> 11 state local > 12 state github    |                           |       |
 lane C simulator   +> 13 simulator core > 14 simulator postgres (also 04) ------------+       |
 lane D dbt         +> 15 dbt staging > 16 dbt history, fact, mart --------------------'       |
 lane E site        +> 18 site from mart (after 07) ------------------------------------> 20 join site
                                                                                               |
                         21 acceptance and long run in CI (also 01, 10, 11) <-------------------'
                                       |
                                       +> 22 documents > 23 Airflow (may be dropped) > 24 hand-off list
```

- **Side by side:** 01 with 02. After 03, lanes A, B, C and D. After 07, lane E too, and 08 with 09. 12 blocks nothing before 24.
- **Longest chain, 13 tickets:** 02, 03, 04, 05, 06, 09, 17, 19, 20, 21, 22, 23, 24. The path through 07 and 08 instead of 09 and 17 is as long. Without Airflow it is 12.
- **Docker turns.** Heavy Docker runs on this computer take turns, through `heavy-run`. Tickets 04 to 10, 14, 17, 18, 19, 20 and 23 need Docker for their main tests, so lane A sets the pace and gets the next free turn. Tickets 11 and 12 need Docker only for one volume test. Tickets 13, 15 and 16 mostly do not: 13 runs one short Go container, and 15 and 16 run on DuckDB. Never plan for two Docker lanes to finish faster than one after the other.

## Rules for every ticket

- Branch from `autopilot`. Land as one commit after `bake lint`, `bake test` and the ticket's own checks pass and a reviewer has read it.
- Run Docker tests as `/Users/wisl/vault/repos/wislertt/agent-home/plugins/legate/skills/legate/scripts/heavy-run <command>`.
- Change only the files under "Owns". When a ticket needs another file, stop and write why under `## Comments`.
- Ported code is a start: drop what the contract does not need, and change its imports and paths. Read it with `git show origin/backup/p0-foundations:<path>`.
- A test that starts containers uses a project of its own (`dpbox-test-<random>`) and removes it at the end, also on failure.
- Sizes are changed lines without lock files, and estimates.

## Sources

[Spark 4.1.4 JDBC](https://spark.apache.org/docs/4.1.4/sql-data-sources-jdbc.html), [Trino 484 Iceberg connector](https://trino.io/docs/484/connector/iceberg.html), [dbt-trino snapshot macro](https://github.com/starburstdata/dbt-trino/blob/master/dbt/include/trino/macros/materializations/snapshot.sql), [ECB data API](https://data.ecb.europa.eu/help/api/data), [ECB reference rates](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html), [GitHub release limits](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases) (2 GiB per file), [Airflow CLI](https://airflow.apache.org/docs/apache-airflow/stable/cli-and-env-variables-ref.html).

Checked on 2026-12-30: the ECB request above answers, and has rates for 2025-12-31, 2026-01-02 and 01-05 but none for 01-01, 01-03 or 01-04.

**Not checked:**

- dbt snapshots, `MERGE`, `CREATE OR REPLACE TABLE` and `DROP TABLE` through Trino on Polaris with vended credentials (ticket 08). The spike proved a Spark write and a Trino read only.
- RustFS 1.1.0 user setup run twice (ticket 06).
- Memory of Spark, Trino and dbt with real tables. The first attempt's batch stage peaked at 2.47 GB with one row (ticket 10).
- That `amount_eur` rounds alike in Trino and DuckDB (ticket 19 compares them).
- `airflow dags test` running this DAG on macOS and on the arm runner (ticket 23).

## Further Notes

Departures from this spec go here.

- 2026-12-30, ticket 10: `bake measure` also writes `longest_gap_seconds` and exits 1, with no file, when a stage ran over 15 s without a good sample, since lost samples make the peak read low. Affects ticket 21, which reads the file.
- Ticket 17, "ECB input": the answer is checked before it is stored, not after, because a stored file is never replaced; a redirect is refused, and the four currencies must have the same dates in the window. Affects tickets 17 and 19.
- Ticket 07: `bake query trino` never restarts a running Trino. It exits 1 when that Trino runs as another principal, and runs of one Compose project take turns. Affects tickets 08, 10, 17 and 18: stop the Trino, or pass its principal.
- Ticket 17, "ECB input": the answer is checked before it is stored, not after, because a stored file is never replaced; a redirect is refused, and the four currencies must have the same dates in the window. Affects tickets 17 and 19.
- 2026-12-30, ticket 11, the state store. Affects ticket 12.
    - `bake state push` and `bake state pull` refuse when the newest snapshot was saved from another Compose project, so two worktrees that share one `STATE_DIR` cannot delete or restore each other's state. `--any-project` accepts it, to move state between machines.
    - `bake state push` refuses a project with no volumes. Otherwise three pushes after `bake down --volumes` would delete every good snapshot.
    - `bake state push` refuses while the newest snapshot cannot be restored. `bake state rollback --yes` deletes that one.
    - After a pull or `bake handoff load` that did not finish, `bake state push` and `bake handoff save` refuse until one finishes or `bake down --volumes` deletes every volume.
    - `bake state rollback` and `bake state reset` without `--yes` exit 0 when nothing is saved, since there is nothing to delete.
- 2026-12-30, ticket 12, the `github-release` backend. Affects the daily schedule that will use it.
    - It locks with an asset, `bake-state.lock`, in the release. A killed job leaves it, and every later command stops until it is freed with the command the error prints.
    - It needs `GITHUB_REPOSITORY`, and `contents: write` also to pull.
    - It refuses an empty `ENV`. The daily schedule also needs an Actions `concurrency` group, since the lock makes a second job fail and not wait.
    - Both backends refuse a label that holds two dots in a row or ends in a dot, since GitHub renames such a file.
    - `bake state rollback --yes` and `bake state reset --yes` delete nothing when another command changed the snapshots after they were listed.
    - After `--any-project`, later pushes delete the other project's snapshots. With the `local` backend, a `STATE_DIR` per project avoids this.
    - `StateError` moved from `scripts/bakefile/state_store.py` to `scripts/bakefile/errors.py`, since both backends raise it.
