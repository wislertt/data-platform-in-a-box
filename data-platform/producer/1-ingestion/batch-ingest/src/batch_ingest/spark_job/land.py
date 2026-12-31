"""Land one logical date in the raw tables named on the command line, each once. Runs in the Spark image, on Python 3.10."""

import argparse
import os
import sys
from datetime import date, timedelta
from typing import NamedTuple

from pyspark.sql import Column, DataFrame, SparkSession
from pyspark.sql import functions as F

POLARIS = "http://polaris:8181/api/catalog"
PAYMENTS_URL = "jdbc:postgresql://postgres:5432/payments"
PAYMENTS_USER = "sa_spark"


class Table(NamedTuple):
    source: str
    # name and Spark type, in order
    columns: tuple[tuple[str, str], ...]
    # a copy of the source as it is now, not the rows of the day
    full_copy: bool


TIMES = (("created_at", "timestamp"), ("updated_at", "timestamp"))


def strings(*names: str) -> tuple[tuple[str, str], ...]:
    return tuple((name, "string") for name in names)


TABLES = {
    "oltp_payments": Table(
        "payment",
        (
            *strings("payment_id", "card_id", "merchant_id"),
            ("amount", "decimal(12,2)"),
            *strings("currency", "status", "decline_reason"),
            *TIMES,
        ),
        False,
    ),
    "oltp_cards": Table(
        "card",
        (*strings("card_id", "customer_id", "brand", "last4", "status"), *TIMES),
        True,
    ),
    "oltp_merchants": Table(
        "merchant",
        (
            *strings("merchant_id", "name", "risk_category", "country_code", "tz"),
            *TIMES,
        ),
        True,
    ),
}


def session() -> SparkSession:
    catalog = "spark.sql.catalog.pay"
    spark = (
        SparkSession.builder.appName("land")
        .config(
            "spark.sql.extensions",
            "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions",
        )
        .config(catalog, "org.apache.iceberg.spark.SparkCatalog")
        .config(f"{catalog}.type", "rest")
        .config(f"{catalog}.uri", POLARIS)
        .config(f"{catalog}.oauth2-server-uri", f"{POLARIS}/v1/oauth/tokens")
        .config(f"{catalog}.warehouse", "pay")
        .config(f"{catalog}.credential", os.environ["POLARIS_CREDENTIAL"])
        .config(f"{catalog}.scope", "PRINCIPAL_ROLE:ALL")
        .config(f"{catalog}.header.X-Iceberg-Access-Delegation", "vended-credentials")
        .config(f"{catalog}.io-impl", "org.apache.iceberg.aws.s3.S3FileIO")
        .config("spark.sql.session.timeZone", "UTC")
        # Spark's own pattern does not cover `credential`
        .config("spark.redaction.regex", "(?i)secret|password|token|credential")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("WARN")
    return spark


def query(spark: SparkSession, sql: str) -> DataFrame:
    """`sql` run by Postgres."""
    return (
        spark.read.format("jdbc")
        .option("url", PAYMENTS_URL)
        .option("driver", "org.postgresql.Driver")
        .option("user", PAYMENTS_USER)
        .option("password", os.environ["PAYMENTS_PASSWORD"])
        .option("query", sql)
        .load()
    )


def source_sql(table: Table, day: date) -> str:
    names = ", ".join(name for name, _ in table.columns)
    sql = f"select {names} from public.{table.source}"
    if table.full_copy:
        return sql
    start, end = (f"timestamptz '{d} 00:00:00+00'" for d in (day, day + timedelta(1)))
    return f"{sql} where created_at >= {start} and created_at < {end}"


def date_column(day: date) -> Column:
    return F.lit(day.isoformat()).cast("date")


def has_day(spark: SparkSession, name: str, day: date) -> bool:
    target = f"pay.raw.{name}"
    return spark.catalog.tableExists(target) and not (
        spark.table(target).where(F.col("_logical_date") == date_column(day)).isEmpty()
    )


def refusal(spark: SparkSession, names: list[str], day: date) -> str | None:
    """Why the OLTP, as it is now, cannot give `day`; None when it can."""
    [days] = query(
        spark,
        f"select count(*) filter (where logical_date = date '{day}') as same,"
        f" count(*) filter (where logical_date > date '{day}') as later"
        " from public.simulated_day",
    ).collect()
    if not days["same"]:
        return f"simulated_day has no row for {day}: simulate that date first"
    missing = [n for n in names if TABLES[n].full_copy and not has_day(spark, n, day)]
    if days["later"] and missing:
        return (
            f"a date after {day} is simulated and raw.{missing[0]} has no rows for"
            f" {day}: a copy taken now would not be that day's"
        )
    return None


def add_day(
    spark: SparkSession,
    name: str,
    columns: tuple[tuple[str, str], ...],
    rows: DataFrame,
    source: str,
    day: date,
    loaded_at: str,
) -> None:
    """Add `rows` as the day of `raw.<name>` in one commit, unless the table already has the day."""
    target = f"pay.raw.{name}"
    declared = ", ".join(f"{column} {kind}" for column, kind in columns)
    spark.sql(
        f"CREATE TABLE IF NOT EXISTS {target} ({declared}, _logical_date date,"
        " _loaded_at timestamp, _source string)"
        " USING iceberg PARTITIONED BY (_logical_date)"
    )
    if has_day(spark, name, day):
        print(f"raw.{name}: already has {day}", flush=True)
        return
    rows.select(
        *(F.col(column).cast(kind) for column, kind in columns),
        date_column(day).alias("_logical_date"),
        F.lit(loaded_at).cast("timestamp").alias("_loaded_at"),
        F.lit(source).alias("_source"),
    ).writeTo(target).append()
    print(f"raw.{name}: added {day}", flush=True)


def changed_types(rows: DataFrame, table: Table) -> list[str]:
    """The columns that Postgres now gives another type than the table's."""
    found = {f.name: f.dataType.simpleString() for f in rows.schema.fields}
    return [
        f"{column} is {found[column]}, not {kind}"
        for column, kind in table.columns
        if found[column] != kind
    ]


def land(spark: SparkSession, name: str, day: date, loaded_at: str) -> None:
    """Add the day's copy of an OLTP table to `raw.<name>`."""
    table = TABLES[name]
    rows = query(spark, source_sql(table, day))
    # a cast would round or rewrite the values without a word
    if changed := changed_types(rows, table):
        sys.exit(f"public.{table.source} changed: {', '.join(changed)}")
    if table.full_copy and not has_day(spark, name, day):
        # read first, then ask again: a later date may have been simulated since the job started
        rows = rows.localCheckpoint()
        if why := refusal(spark, [name], day):
            sys.exit(why)
    add_day(
        spark,
        name,
        table.columns,
        rows,
        f"postgres.payments.{table.source}",
        day,
        loaded_at,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--logical-date", required=True, type=date.fromisoformat)
    parser.add_argument("--loaded-at", required=True)
    parser.add_argument("tables", nargs="+", choices=TABLES)
    args = parser.parse_args()

    spark = session()
    try:
        if why := refusal(spark, args.tables, args.logical_date):
            sys.exit(why)
        for name in args.tables:
            land(spark, name, args.logical_date, args.loaded_at)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
