"""`land-ecb` against a real core. One story in order, each step a module fixture, so Spark starts three times."""

import subprocess
import tempfile
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ClientError
from core_helpers import Core
from ecb_server import CSV, EcbServer
from helpers import LEAF

from batch_ingest.ecb import day_file, object_key, raw_store

TABLE = "ecb_fx_rates"
# 01-02 is a Friday, 01-03 a Saturday
FRIDAY, SATURDAY = date(2026, 1, 2), date(2026, 1, 3)
NO_CHF, BAD_VALUE, SERVER_DOWN = (
    date(2026, 1, 4),
    date(2026, 1, 5),
    date(2026, 1, 6),
)
FIRST_LOADED_AT = "2026-12-30T08:00:00.123456+00:00"
LATER_LOADED_AT = "2026-12-31T09:00:00+07:00"


class EcbCore(Core):
    def land_ecb(self, day: date, loaded_at: str, source: str) -> tuple[int, str]:
        """The leaf's command: its exit code and everything it printed, Spark's log included."""
        with tempfile.TemporaryFile("w+") as out:
            code = subprocess.run(
                ["bake", "land-ecb", "--logical-date", day.isoformat()]
                + ["--loaded-at", loaded_at, "--source", source],
                cwd=LEAF,
                env=self._bake_env(),
                stdout=out,
                stderr=subprocess.STDOUT,
                timeout=900,
                check=False,
            ).returncode
            out.seek(0)
            output = out.read()
        print(output)
        return code, output

    def store(self) -> tuple[Any, str]:
        """The raw bucket as `sa-spark` reaches it."""
        return raw_store("d", self.project, "rustfs")

    def stored(self, day: date) -> bytes | None:
        s3, bucket = self.store()
        key = object_key(day)
        if not s3.list_objects_v2(Bucket=bucket, Prefix=key).get("KeyCount"):
            return None
        return s3.get_object(Bucket=bucket, Key=key)["Body"].read()


@dataclass(frozen=True)
class Run:
    code: int
    output: str
    rows: list[dict[str, Any]]
    snapshots: dict[str, list[int]]


def run(core: EcbCore, day: date, loaded_at: str, source: str) -> Run:
    code, output = core.land_ecb(day, loaded_at, source)
    return Run(code, output, core.rows(TABLE), core.snapshots())


def on(day: date, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in rows if row["_logical_date"] == day]


@pytest.fixture(scope="module")
def core() -> Generator[EcbCore]:
    new = Core.new()
    core = EcbCore(new.project, new.aws_config)
    try:
        core.root_bake("up")
        yield core
    finally:
        subprocess.run(
            ["docker", "rm", "--force", core.spark_container],
            capture_output=True,
            check=False,
        )
        core.root_bake("down", "--volumes")


@pytest.fixture(scope="module")
def refused(core: EcbCore, tmp_path_factory: pytest.TempPathFactory) -> dict[date, Run]:
    """A file with a currency missing, one with a malformed value, and a server that fails."""
    folder: Path = tmp_path_factory.mktemp("ecb")
    text = CSV.read_text()
    no_chf = folder / "no_chf.csv"
    no_chf.write_text(
        "".join(line for line in text.splitlines(True) if ",CHF," not in line)
    )
    bad = folder / "bad.csv"
    bad.write_text(text.replace("2026-01-05,1.1664", "2026-01-05,n/a"))
    with EcbServer.running() as server:
        server.status = 503
        return {
            NO_CHF: run(core, NO_CHF, FIRST_LOADED_AT, str(no_chf)),
            BAD_VALUE: run(core, BAD_VALUE, FIRST_LOADED_AT, str(bad)),
            SERVER_DOWN: run(core, SERVER_DOWN, FIRST_LOADED_AT, server.url),
        }


@pytest.fixture(scope="module")
def saturday(core: EcbCore, refused: dict[date, Run]) -> Run:
    return run(core, SATURDAY, FIRST_LOADED_AT, str(CSV))


@dataclass(frozen=True)
class Fetched:
    run: Run
    sent: bytes
    paths: list[str]


@pytest.fixture(scope="module")
def friday(core: EcbCore, saturday: Run) -> Fetched:
    with EcbServer.running() as server:
        server.body = CSV.read_bytes().replace(b"\n", b"\r\n")
        done = run(core, FRIDAY, FIRST_LOADED_AT, server.url)
        return Fetched(done, server.body, [path for path, _ in server.requests])


@pytest.fixture(scope="module")
def rerun(core: EcbCore, friday: Fetched) -> Run:
    """Saturday again, with its source gone."""
    return run(core, SATURDAY, LATER_LOADED_AT, "/no/such/exr.csv")


def test_a_missing_currency_or_a_malformed_value_exits_1_and_writes_no_row(
    core: EcbCore, refused: dict[date, Run]
) -> None:
    for day, message in ((NO_CHF, "no rate for CHF"), (BAD_VALUE, "'n/a' is not")):
        assert refused[day].code == 1, refused[day].output
        assert message in refused[day].output
        assert refused[day].rows == []
        assert refused[day].snapshots == {}
        assert core.stored(day) is None


def test_a_failed_fetch_exits_1_and_stores_nothing(
    core: EcbCore, refused: dict[date, Run]
) -> None:
    assert refused[SERVER_DOWN].code == 1, refused[SERVER_DOWN].output
    assert "after 3 tries" in refused[SERVER_DOWN].output
    assert core.stored(SERVER_DOWN) is None


def test_a_saturday_lands_the_rates_of_its_window_up_to_friday(saturday: Run) -> None:
    assert saturday.code == 0, saturday.output
    rows = saturday.rows
    assert len(rows) == 12
    assert max(row["rate_date"] for row in rows) == FRIDAY
    # 12-23 is 11 days back, 01-05 is after the day
    assert min(row["rate_date"] for row in rows) == date(2025, 12, 24)
    [jpy] = [r for r in rows if (r["currency"], r["rate_date"]) == ("JPY", FRIDAY)]
    assert jpy == {
        "currency": "JPY",
        "rate_date": FRIDAY,
        "units_per_eur": Decimal("184.04000000"),
        "_logical_date": SATURDAY,
        "_loaded_at": datetime(2026, 12, 30, 8, 0, 0, 123456, tzinfo=UTC),
        "_source": "ecb.exr",
    }


def test_the_stored_object_is_byte_for_byte_what_the_server_sent(
    core: EcbCore, friday: Fetched
) -> None:
    assert friday.run.code == 0, friday.run.output
    assert friday.paths == [
        "/data?startPeriod=2025-12-23&endPeriod=2026-01-02&format=csvdata"
    ]
    assert core.stored(FRIDAY) == friday.sent
    assert len(on(FRIDAY, friday.run.rows)) == 16


def test_a_rerun_with_the_source_gone_reads_the_stored_file_and_adds_no_row(
    friday: Fetched, rerun: Run
) -> None:
    assert rerun.code == 0, rerun.output
    assert rerun.snapshots == friday.run.snapshots
    assert len(on(SATURDAY, rerun.rows)) == 12
    assert {row["_loaded_at"] for row in on(SATURDAY, rerun.rows)} == {
        datetime(2026, 12, 30, 8, 0, 0, 123456, tzinfo=UTC)
    }


def test_a_refusal_by_the_store_is_not_taken_for_a_missing_file(core: EcbCore) -> None:
    s3, bucket = core.store()
    missing = object_key(date(2026, 2, 1))
    # why the file is looked for by listing: a missing object is refused, not "not found"
    with pytest.raises(ClientError) as head:
        s3.head_object(Bucket=bucket, Key=missing)
    assert head.value.response["Error"]["Code"] in {"403", "AccessDenied"}
    with pytest.raises(ClientError, match="AccessDenied"):
        s3.get_object(Bucket=bucket, Key=missing)
    assert not s3.list_objects_v2(Bucket=bucket, Prefix=missing).get("KeyCount")

    other = bucket.replace("-raw-", "-int-")
    with EcbServer.running() as server:
        with pytest.raises(ClientError, match="AccessDenied"):
            day_file(s3, other, date(2026, 2, 1), server.url)
        assert server.requests == []


def test_no_run_prints_a_secret(
    refused: dict[date, Run], saturday: Run, friday: Fetched, rerun: Run
) -> None:
    for done in (*refused.values(), saturday, friday.run, rerun):
        assert done.output.count("local-secret") == 0
