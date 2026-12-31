"""The ECB file and its rates, with no Docker: a local HTTP server for the source, a dict for the bucket."""

import io
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from ecb_server import CSV, EcbServer

from batch_ingest.ecb import DEFAULT_SOURCE, EcbError, day_file
from batch_ingest.spark_job.ecb_rates import window_rates

DAY = date(2026, 1, 3)
KEY = "ecb/_logical_date=2026-01-03/exr.csv"


class Bucket:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def list_objects_v2(self, *, Prefix: str, **_: Any) -> dict[str, int]:
        return {"KeyCount": sum(key.startswith(Prefix) for key in self.objects)}

    def get_object(self, *, Key: str, **_: Any) -> dict[str, io.BytesIO]:
        return {"Body": io.BytesIO(self.objects[Key])}

    def put_object(self, *, Key: str, Body: bytes, **_: Any) -> None:
        self.objects[Key] = Body


@pytest.fixture(autouse=True)
def no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("batch_ingest.ecb.RETRY_SECONDS", 0)


@pytest.fixture
def server() -> Iterator[EcbServer]:
    with EcbServer.running() as running:
        yield running


def test_the_answer_is_stored_byte_for_byte(server: EcbServer) -> None:
    server.body = CSV.read_bytes().replace(b"\n", b"\r\n")
    bucket = Bucket()
    assert day_file(bucket, "raw", DAY, server.url) == server.body
    assert bucket.objects == {KEY: server.body}


def test_the_request_asks_for_the_window_and_names_nobody(server: EcbServer) -> None:
    day_file(Bucket(), "raw", DAY, server.url)
    [(path, headers)] = server.requests
    assert path == "/data?startPeriod=2025-12-24&endPeriod=2026-01-03&format=csvdata"
    assert set(headers) == {"Accept-Encoding", "Host", "User-Agent", "Connection"}
    assert headers["User-Agent"].startswith("Python-urllib/")


def test_a_stored_file_is_read_and_nothing_is_fetched() -> None:
    bucket = Bucket()
    bucket.objects[KEY] = CSV.read_bytes()
    assert day_file(bucket, "raw", DAY, "/no/such/file") == CSV.read_bytes()


@pytest.mark.parametrize(
    ("status", "body", "cut", "asked"),
    [
        (404, b"No results found.", False, 1),
        # a success that is not the whole answer
        (203, CSV.read_bytes(), False, 1),
        (503, b"busy", False, 3),
        (200, b"<!DOCTYPE html>\n<html><body>maintenance</body></html>\n", False, 1),
        (200, b"", False, 1),
        (200, b"KEY,CURRENCY,TIME_PERIOD,OBS_VALUE\n", False, 1),
        # fewer bytes than the Content-Length says
        (200, CSV.read_bytes(), True, 3),
        # no length to check against: the last line stops half way
        (200, CSV.read_bytes()[:-20], False, 1),
    ],
)
def test_a_wrong_or_half_answer_is_not_stored(
    server: EcbServer, status: int, body: bytes, cut: bool, asked: int
) -> None:
    server.status, server.body, server.cut = status, body, cut
    bucket = Bucket()
    with pytest.raises(EcbError):
        day_file(bucket, "raw", DAY, server.url)
    assert bucket.objects == {}
    assert len(server.requests) == asked


def test_a_redirect_is_not_followed(server: EcbServer) -> None:
    with EcbServer.running() as elsewhere:
        server.status, server.location = 302, elsewhere.url
        bucket = Bucket()
        with pytest.raises(EcbError, match="302"):
            day_file(bucket, "raw", DAY, server.url)
        assert elsewhere.requests == []
    assert bucket.objects == {}
    assert len(server.requests) == 1


@pytest.mark.parametrize(
    ("without", "extra", "message"),
    [
        (",CHF,", "", "no rate for CHF"),
        ("", "x,USD,2026-01-01,,t", "USD on 2026-01-01"),
        ("", "x,USD,2026-01-02,1.2,t", "two rates"),
        (",202", "x,USD,2026-02-02,1.2,t", "no rate for CHF, GBP, JPY, USD"),
        # an answer cut at a line end
        (",USD,2026-01-02,", "", "USD has none on 2026-01-02, others do"),
    ],
)
def test_an_answer_with_unusable_rates_is_not_stored(
    server: EcbServer, without: str, extra: str, message: str
) -> None:
    server.body = lines(without=without, extra=extra)
    bucket = Bucket()
    with pytest.raises(EcbError, match=message):
        day_file(bucket, "raw", DAY, server.url)
    assert bucket.objects == {}


def test_a_stored_file_with_unusable_rates_is_named() -> None:
    bucket = Bucket()
    bucket.objects[KEY] = lines(without=",CHF,")
    with pytest.raises(EcbError, match=f"s3://raw/{KEY}.*no rate for CHF"):
        day_file(bucket, "raw", DAY, "/no/such/file")


def test_a_network_failure_is_retried_twice(server: EcbServer) -> None:
    server.drop = 2
    bucket = Bucket()
    day_file(bucket, "raw", DAY, server.url)
    assert len(server.requests) == 3
    assert bucket.objects == {KEY: CSV.read_bytes()}


def test_a_server_that_does_not_answer_is_given_up_on(
    server: EcbServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("batch_ingest.ecb.TIMEOUT_SECONDS", 0.05)
    server.stall = True
    with pytest.raises(EcbError, match="3 tries: .*timed out"):
        day_file(Bucket(), "raw", DAY, server.url)


def test_the_default_source_asks_for_the_four_currencies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []

    def answer(url: str) -> bytes:
        asked.append(url)
        return CSV.read_bytes()

    monkeypatch.setattr("batch_ingest.ecb.fetch", answer)
    day_file(Bucket(), "raw", DAY, DEFAULT_SOURCE)
    assert asked == [
        (
            "https://data-api.ecb.europa.eu/service/data/EXR/D.USD+GBP+CHF+JPY.EUR.SP00.A"
            "?startPeriod=2025-12-24&endPeriod=2026-01-03&format=csvdata"
        )
    ]


def test_a_source_that_cannot_be_reached_is_an_error() -> None:
    with EcbServer.running() as gone:
        url = gone.url
    with pytest.raises(EcbError, match="3 tries"):
        day_file(Bucket(), "raw", DAY, url)


def test_rows_from_ten_days_before_the_day_to_the_day_are_kept() -> None:
    rates = window_rates(CSV.read_bytes(), DAY)
    assert sorted({rate.rate_date for rate in rates}) == [
        date(2025, 12, 24),
        date(2025, 12, 31),
        date(2026, 1, 2),
    ]
    assert len(rates) == 12
    assert ("JPY", date(2026, 1, 2), Decimal("184.04")) in rates


def lines(*, without: str = "", extra: str = "") -> bytes:
    kept = [
        line
        for line in CSV.read_text().splitlines()
        if not without or without not in line
    ]
    return "\n".join([*kept, *([extra] if extra else [])]).encode() + b"\n"


def test_a_currency_with_no_rate_in_the_window_is_an_error() -> None:
    with pytest.raises(ValueError, match="no rate for CHF"):
        window_rates(lines(without=",CHF,"), DAY)


@pytest.mark.parametrize("value", ["", "NaN", "-1.1", "0", "1,5", "1.123456789", "1e3"])
def test_a_malformed_value_is_an_error(value: str) -> None:
    row = f'x,USD,2026-01-01,"{value}",t'
    with pytest.raises(ValueError, match="USD on 2026-01-01"):
        window_rates(lines(extra=row), DAY)


def test_a_malformed_date_is_an_error() -> None:
    with pytest.raises(ValueError, match=r"02\.01\.2026"):
        window_rates(lines(extra="x,USD,02.01.2026,1.1,t"), DAY)


def test_columns_are_found_by_name() -> None:
    rows = [line.split(",", 4) for line in CSV.read_text().splitlines()]
    moved = "".join(
        f"{value},{title},{day},{key},{currency}\n"
        for key, currency, day, value, title in rows
    )
    assert window_rates(moved.encode(), DAY) == window_rates(CSV.read_bytes(), DAY)


def test_a_value_keeps_every_digit() -> None:
    # as a float this is 1234567890.1234567
    data = CSV.read_bytes().replace(
        b"2026-01-02,184.04", b"2026-01-02,1234567890.12345678"
    )
    rates = window_rates(data, DAY)
    assert ("JPY", date(2026, 1, 2), Decimal("1234567890.12345678")) in rates


def test_two_rates_of_one_currency_on_one_date_are_an_error() -> None:
    with pytest.raises(ValueError, match="two rates"):
        window_rates(lines(extra="x,USD,2026-01-02,1.2,t"), DAY)
