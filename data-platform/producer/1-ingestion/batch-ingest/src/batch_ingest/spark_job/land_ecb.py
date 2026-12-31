"""Add the ECB rates of one logical date to `raw.ecb_fx_rates`, once. Runs in the Spark image, on Python 3.10."""

import argparse
from datetime import date
from pathlib import Path

from ecb_rates import window_rates
from land import add_day, session

COLUMNS = (
    ("currency", "string"),
    ("rate_date", "date"),
    ("units_per_eur", "decimal(18,8)"),
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--logical-date", required=True, type=date.fromisoformat)
    parser.add_argument("--loaded-at", required=True)
    parser.add_argument("--ecb-file", required=True, type=Path)
    args = parser.parse_args()

    rates = window_rates(args.ecb_file.read_bytes(), args.logical_date)
    spark = session()
    try:
        schema = ", ".join(f"{name} {kind}" for name, kind in COLUMNS)
        add_day(
            spark,
            "ecb_fx_rates",
            COLUMNS,
            spark.createDataFrame(rates, schema),
            "ecb.exr",
            args.logical_date,
            args.loaded_at,
        )
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
