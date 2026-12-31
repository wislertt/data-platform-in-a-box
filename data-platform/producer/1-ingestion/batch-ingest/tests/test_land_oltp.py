"""`land-oltp` against a real core. One story in order, each step a module fixture, so Spark starts nine times."""

import subprocess
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from core_helpers import TABLES, Core
from helpers import LEAF

D1, D2, D3, D4 = "2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04"
FIRST_LOADED_AT = "2026-12-30T08:00:00.123456+00:00"
# the same moment as 2026-12-31T02:00:00Z, in another zone
LATER_LOADED_AT = "2026-12-31T09:00:00+07:00"

DAY_ONE = f"""
insert into customer values ('cus_000001', 'DE', 'Europe/Berlin', '2025-12-30 00:00:00+00', '2025-12-31 00:00:00+00');
insert into card values
    ('card_000001', 'cus_000001', 'visa', '0042', 'active', '2025-12-30 01:02:03.000004+00', '2025-12-31 05:06:07.000008+00'),
    ('card_000002', 'cus_000001', 'mastercard', '4242', 'active', '2025-12-30 00:00:00+00', '2025-12-31 00:00:00+00');
insert into merchant values
    ('mer_000001', 'Café Ünïcode', 'low', 'FR', 'Europe/Paris', '2025-12-29 09:10:11.000012+00', '2025-12-31 13:14:15.000016+00');
insert into payment values
    ('pay_before', 'card_000001', 'mer_000001', 999.99, 'EUR', 'approved', null, '2025-12-31 23:59:59.999999+00', '2025-12-31 23:59:59.999999+00'),
    ('pay_first', 'card_000001', 'mer_000001', 10.10, 'EUR', 'approved', null, '2026-01-01 00:00:00+00', '2026-01-01 00:00:00+00'),
    ('pay_eur', 'card_000002', 'mer_000001', 0.20, 'EUR', 'declined', 'insufficient_funds', '2026-01-01 12:00:00+00', '2026-01-02 12:00:05.000001+00'),
    ('pay_usd', 'card_000001', 'mer_000001', 9999999999.99, 'USD', 'approved', null, '2026-01-01 23:59:59.999999+00', '2026-01-01 23:59:59.999999+00'),
    ('pay_jpy', 'card_000002', 'mer_000001', 1500, 'JPY', 'approved', null, '2026-01-01 08:00:00+07', '2026-01-01 08:00:00+07'),
    ('pay_next', 'card_000001', 'mer_000001', 5.00, 'EUR', 'approved', null, '2026-01-02 00:00:00+00', '2026-01-02 00:00:00+00');
insert into simulated_day values ('{D1}', 42, 4, false);
"""
# 'pay_jpy' was made at 01:00 UTC on D1
DAY_ONE_IDS = {"pay_first", "pay_eur", "pay_usd", "pay_jpy"}
DAY_TWO = f"""
update card set status = 'blocked', updated_at = '{D2} 00:00:00+00' where card_id = 'card_000002';
update merchant set risk_category = 'high', updated_at = '{D2} 00:00:00+00';
insert into simulated_day values ('{D2}', 42, 1, false);
"""


@dataclass(frozen=True)
class Run:
    code: int
    output: str
    rows: dict[str, list[dict[str, Any]]]
    snapshots: dict[str, list[int]]


def run(core: Core, logical_date: str, loaded_at: str) -> Run:
    code, output = core.land_oltp(logical_date, loaded_at)
    print(output)
    return Run(code, output, {t: core.rows(t) for t in TABLES}, core.snapshots())


@pytest.fixture(scope="module")
def core() -> Iterator[Core]:
    core = Core.new()
    try:
        core.root_bake("up")
        core.psql((LEAF / "tests" / "oltp.sql").read_text())
        core.psql(DAY_ONE)
        yield core
    finally:
        # a failed kill test can leave the job running, which would hold the network
        subprocess.run(
            ["docker", "rm", "--force", core.spark_container],
            capture_output=True,
            check=False,
        )
        core.root_bake("down", "--volumes")


@pytest.fixture(scope="module")
def missing_day(core: Core) -> Run:
    return run(core, "2026-01-05", FIRST_LOADED_AT)


@pytest.fixture(scope="module")
def first_load(core: Core, missing_day: Run) -> Run:
    return run(core, D1, FIRST_LOADED_AT)


@pytest.fixture(scope="module")
def rerun(core: Core, first_load: Run) -> Run:
    """The first date again, after the next date changed the cards and merchants."""
    core.psql(DAY_TWO)
    return run(core, D1, LATER_LOADED_AT)


@dataclass(frozen=True)
class Killed:
    payments: list[dict[str, Any]]
    cards: list[dict[str, Any]]
    merchants: list[dict[str, Any]]
    process_arguments: str
    exit_code: int
    output: str


def wait_until(condition: Callable[[], bool], process: subprocess.Popen[str]) -> None:
    deadline = time.monotonic() + 600
    while not condition():
        assert process.poll() is None, "the job ended"
        assert time.monotonic() < deadline, "timed out"
        time.sleep(1)


def on(day: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in rows if row["_logical_date"] == date.fromisoformat(day)]


@pytest.fixture(scope="module")
def killed(core: Core, rerun: Run, tmp_path_factory: pytest.TempPathFactory) -> Killed:
    """A job for the second date, stuck reading `card` after it loaded the payments, and killed there."""
    holder = core.hold_table("card")
    try:
        deadline = time.monotonic() + 60
        while not core.table_is_held("card"):
            assert time.monotonic() < deadline, "the card table was never locked"
            time.sleep(1)
        log = Path(tmp_path_factory.mktemp("killed")) / "log"
        with log.open("w") as out:
            job = core.start_land_oltp(D2, FIRST_LOADED_AT, out)
            try:
                wait_until(lambda: bool(on(D2, core.rows("oltp_payments"))), job)
                arguments = core.docker(
                    "top", core.spark_container, "-ww", "-eo", "pid,args"
                )
                arguments += core.docker(
                    "inspect",
                    "--format",
                    "{{json .Config.Entrypoint}} {{json .Config.Cmd}}",
                    core.spark_container,
                )
                core.docker("kill", core.spark_container)
                code = job.wait(timeout=120)
            finally:
                job.kill()
    finally:
        core.release_table(holder)
    return Killed(
        on(D2, core.rows("oltp_payments")),
        on(D2, core.rows("oltp_cards")),
        on(D2, core.rows("oltp_merchants")),
        arguments,
        code,
        log.read_text(),
    )


@pytest.fixture(scope="module")
def too_late(core: Core, killed: Killed) -> tuple[Run, Run]:
    """The killed date again once a third date is simulated, then before it was."""
    core.psql(f"insert into simulated_day values ('{D3}', 42, 0, false);")
    refused = run(core, D2, FIRST_LOADED_AT)
    core.psql(f"delete from simulated_day where logical_date = '{D3}';")
    return refused, run(core, D2, LATER_LOADED_AT)


def test_a_date_missing_in_simulated_day_exits_1_and_writes_nothing(
    missing_day: Run,
) -> None:
    assert missing_day.code == 1, missing_day.output
    assert "simulated_day has no row for 2026-01-05" in missing_day.output
    assert missing_day.snapshots == {}


def test_payments_of_the_day_land_from_its_first_instant_to_before_the_next(
    first_load: Run,
) -> None:
    assert first_load.code == 0, first_load.output
    ids = [row["payment_id"] for row in first_load.rows["oltp_payments"]]
    assert sorted(ids) == sorted(DAY_ONE_IDS)


def test_sums_per_currency_equal_postgres(core: Core, first_load: Run) -> None:
    landed: dict[str, tuple[int, Decimal]] = {}
    for row in first_load.rows["oltp_payments"]:
        count, total = landed.get(row["currency"], (0, Decimal(0)))
        landed[row["currency"]] = (count + 1, total + row["amount"])
    found = core.psql(
        "select currency, count(*), sum(amount) from payment"
        " where created_at >= '2026-01-01 00:00:00+00'"
        " and created_at < '2026-01-02 00:00:00+00' group by currency;"
    )
    in_postgres = {
        currency: (int(count), Decimal(total))
        for currency, count, total in (line.split("|") for line in found.split())
    }
    assert landed == in_postgres
    assert landed == {
        "EUR": (2, Decimal("10.30")),
        "USD": (1, Decimal("9999999999.99")),
        "JPY": (1, Decimal("1500.00")),
    }


def utc(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=UTC)


def landed(run: Run, table: str, key: str, value: str) -> dict[str, Any]:
    [row] = [r for r in run.rows[table] if r[key] == value]
    return row


def test_rows_keep_their_values_and_carry_the_metadata_columns(
    first_load: Run,
) -> None:
    def metadata(source: str) -> dict[str, Any]:
        return {
            "_logical_date": date(2026, 1, 1),
            "_loaded_at": utc(2026, 12, 30, 8, 0, 0, 123456),
            "_source": f"postgres.payments.{source}",
        }

    assert landed(first_load, "oltp_payments", "payment_id", "pay_eur") == {
        "payment_id": "pay_eur",
        "card_id": "card_000002",
        "merchant_id": "mer_000001",
        "amount": Decimal("0.20"),
        "currency": "EUR",
        "status": "declined",
        "decline_reason": "insufficient_funds",
        "created_at": utc(2026, 1, 1, 12),
        "updated_at": utc(2026, 1, 2, 12, 0, 5, 1),
        **metadata("payment"),
    }
    assert landed(first_load, "oltp_cards", "card_id", "card_000001") == {
        "card_id": "card_000001",
        "customer_id": "cus_000001",
        "brand": "visa",
        "last4": "0042",
        "status": "active",
        "created_at": utc(2025, 12, 30, 1, 2, 3, 4),
        "updated_at": utc(2025, 12, 31, 5, 6, 7, 8),
        **metadata("card"),
    }
    assert landed(first_load, "oltp_merchants", "merchant_id", "mer_000001") == {
        "merchant_id": "mer_000001",
        "name": "Café Ünïcode",
        "risk_category": "low",
        "country_code": "FR",
        "tz": "Europe/Paris",
        "created_at": utc(2025, 12, 29, 9, 10, 11, 12),
        "updated_at": utc(2025, 12, 31, 13, 14, 15, 16),
        **metadata("merchant"),
    }
    # written in Postgres at +07:00
    jpy = landed(first_load, "oltp_payments", "payment_id", "pay_jpy")
    assert jpy["created_at"] == utc(2026, 1, 1, 1)
    assert [len(first_load.rows[t]) for t in TABLES] == [4, 2, 1]


def test_raw_tables_are_partitioned_by_logical_date(
    core: Core, first_load: Run
) -> None:
    catalog = core.catalog()
    for name in TABLES:
        table = catalog.load_table(("raw", name))
        [field] = table.spec().fields
        source = table.schema().find_column_name(field.source_id)
        assert (source, str(field.transform)) == ("_logical_date", "identity")


def test_a_rerun_adds_nothing_and_keeps_the_old_loaded_at(
    first_load: Run, rerun: Run
) -> None:
    assert rerun.code == 0, rerun.output
    assert rerun.snapshots == first_load.snapshots
    for name in TABLES:
        key = lambda row: str(sorted(row.items()))
        assert sorted(rerun.rows[name], key=key) == sorted(
            first_load.rows[name], key=key
        )


def test_a_killed_run_leaves_each_table_whole_or_without_the_date(
    killed: Killed,
) -> None:
    assert killed.exit_code == 1, killed.output
    assert [row["payment_id"] for row in killed.payments] == ["pay_next"]
    assert killed.cards == []
    assert killed.merchants == []


def test_the_logins_are_on_no_spark_command_line(killed: Killed) -> None:
    assert "org.apache.spark.deploy.SparkSubmit" in killed.process_arguments
    # a failure must not print what it found
    leaked = [
        word
        for word in ("local-secret", "sa_spark", "sa-spark")
        if word in killed.process_arguments
    ]
    assert leaked == []


def test_a_copy_that_would_no_longer_be_the_days_is_refused(
    killed: Killed, too_late: tuple[Run, Run]
) -> None:
    refused, _ = too_late
    assert refused.code == 1, refused.output
    assert "a date after 2026-01-02 is simulated" in refused.output
    assert on(D2, refused.rows["oltp_cards"]) == []
    assert on(D2, refused.rows["oltp_payments"]) == killed.payments


def test_a_killed_run_started_again_completes_the_other_two_tables(
    killed: Killed, too_late: tuple[Run, Run]
) -> None:
    _, done = too_late
    assert done.code == 0, done.output
    assert on(D2, done.rows["oltp_payments"]) == killed.payments
    cards = on(D2, done.rows["oltp_cards"])
    assert sorted((c["card_id"], c["status"]) for c in cards) == [
        ("card_000001", "active"),
        ("card_000002", "blocked"),
    ]
    [merchant] = on(D2, done.rows["oltp_merchants"])
    assert merchant["risk_category"] == "high"
    assert len(done.rows["oltp_cards"]) == 4


@pytest.fixture(scope="module")
def overtaken(
    core: Core,
    too_late: tuple[Run, Run],
    tmp_path_factory: pytest.TempPathFactory,
) -> Run:
    """A job for the third date, held before the merchants while the fourth is simulated."""
    core.psql(f"insert into simulated_day values ('{D3}', 42, 0, false);")
    log = Path(tmp_path_factory.mktemp("overtaken")) / "log"
    holder = core.hold_table("merchant")
    try:
        wait_until(lambda: core.table_is_held("merchant"), holder)
        with log.open("w") as out:
            job = core.start_land_oltp(D3, FIRST_LOADED_AT, out)
            try:
                wait_until(lambda: bool(on(D3, core.rows("oltp_cards"))), job)
                core.psql(f"insert into simulated_day values ('{D4}', 42, 0, false);")
                core.release_table(holder)
                code = job.wait(timeout=600)
            finally:
                job.kill()
    finally:
        if holder.poll() is None:
            core.release_table(holder)
    output = log.read_text()
    print(output)
    rows = {t: core.rows(t) for t in TABLES}
    return Run(code, output, rows, core.snapshots())


@pytest.fixture(scope="module")
def only_merchants_missing(core: Core, overtaken: Run) -> Run:
    return run(core, D3, LATER_LOADED_AT)


@pytest.fixture(scope="module")
def drifted(core: Core, only_merchants_missing: Run) -> Run:
    """The fourth date, after the type of the payments' amount changed."""
    core.psql("alter table payment alter column amount type numeric(14, 4);")
    return run(core, D4, FIRST_LOADED_AT)


def test_a_date_simulated_while_the_job_reads_stops_the_copy(overtaken: Run) -> None:
    assert overtaken.code == 1, overtaken.output
    assert "a date after 2026-01-03 is simulated" in overtaken.output
    assert len(on(D3, overtaken.rows["oltp_cards"])) == 2
    assert on(D3, overtaken.rows["oltp_merchants"]) == []


def test_a_date_with_only_the_merchants_missing_is_refused(
    overtaken: Run, only_merchants_missing: Run
) -> None:
    assert only_merchants_missing.code == 1, only_merchants_missing.output
    assert "raw.oltp_merchants has no rows" in only_merchants_missing.output
    assert only_merchants_missing.snapshots == overtaken.snapshots


def test_a_changed_source_type_stops_the_job(
    only_merchants_missing: Run, drifted: Run
) -> None:
    assert drifted.code == 1, drifted.output
    assert "amount is decimal(14,4), not decimal(12,2)" in drifted.output
    assert drifted.snapshots == only_merchants_missing.snapshots


def test_no_run_prints_a_secret(
    missing_day: Run, first_load: Run, rerun: Run, killed: Killed, drifted: Run
) -> None:
    runs = (missing_day, first_load, rerun, killed, drifted)
    for output in (r.output for r in runs):
        assert output.count("local-secret") == 0
