"""The acceptance checks' numbers, each under its done check's id (D1 to D8).

A changed number needs its reason, checked by a reviewer.
"""

# D1
DATES = ("2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04")
PAYMENTS_PER_DATE = 1_000

# D2: the schemas and Postgres tables whose content a rerun must not change
LAKEHOUSE_SCHEMAS = ("raw", "stg", "int", "dim", "fact", "mart")
POSTGRES_TABLES = ("customer", "card", "merchant", "payment", "simulated_day")

# D3
SEED = "42"
OTHER_SEED = "43"
SAME_SEED_DATES = DATES[:2]
SAME_SEED_SCHEMAS = ("dim", "fact", "mart")

# D4: each table of the payments chain and its key; the two history tables may go
TABLE_KEYS = {
    "raw.oltp_payments": ("payment_id",),
    "raw.oltp_cards": ("_logical_date", "card_id"),
    "raw.oltp_merchants": ("_logical_date", "merchant_id"),
    "raw.ecb_fx_rates": ("_logical_date", "currency", "rate_date"),
    "stg.payment": ("payment_id",),
    "stg.card": ("card_id", "updated_at"),
    "stg.merchant": ("merchant_id", "updated_at"),
    "stg.fx_rate": ("_logical_date", "currency"),
    "int.payment_fx_converted": ("payment_id",),
    "dim.card": ("card_sk",),
    "dim.merchant": ("merchant_sk",),
    "fact.payment": ("payment_id",),
    "mart.payment_daily": ("payment_date", "risk_category"),
}
CLOSED_ROWS = 3
CURRENT_ROWS = {"card": 800, "merchant": 200}
CURRENCIES = ("EUR", "USD", "GBP", "CHF", "JPY")
RATE_DATES = dict(zip(DATES, ("2025-12-31", *["2026-01-02"] * 3), strict=True))

# D5
BASE_PATH = "/data-platform-in-a-box/d/"

# D6
# measured 2026-12-31: 2-batch 1.60 GB, 5-site 1.52 GB; 30 days of history with Trino running 2.23 GB
MEMORY_LIMIT_BYTES = 7_000_000_000
# each stage in run order, with the services its samples must show
STAGE_SERVICES = {
    "2-batch": {"store", "postgres", "polaris", "spark", "trino"},
    "5-site": {"store", "postgres", "polaris", "trino", "site"},
}
MEMORY_DATE = DATES[0]

# D7
LONG_RUN_DAYS = 30
# 90,000,000 bytes at day 30, 42,000,000 at day 10
# measured 2026-12-31: archive 27 MB at day 10, 57 MB at day 30; day 1 208 to 263 s, later days 107 to 160 s
ARCHIVE_BASE_BYTES = 18_000_000
ARCHIVE_BYTES_PER_DAY = 2_400_000
DAY_LIMIT_SECONDS = 420
GROWTH_LIMIT = 1.5
# below it, too few days are left from day 3 on to compare the last five with
GROWTH_FROM_DAYS = 10
# a hung command fails on its own, long before the step's limit
COMMAND_LIMIT_SECONDS = 600

# D8
NO_HELLO_PATHS = ("data-platform/", "scripts/", ".github/", "tests/e2e/")
