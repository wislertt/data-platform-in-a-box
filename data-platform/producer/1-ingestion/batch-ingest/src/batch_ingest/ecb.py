"""The ECB file of one logical date: fetched once, stored as received in the raw bucket, read from there afterwards."""

import http.client
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

from object_store import StoreCompose, get_store, store_users
from object_store.buckets import s3_client_as
from platform_kit.compose import Env
from platform_kit.naming import bucket_name, load_platform_config

from batch_ingest.spark_job.ecb_rates import window_rates, window_start

DEFAULT_SOURCE = (
    "https://data-api.ecb.europa.eu/service/data/EXR/D.USD+GBP+CHF+JPY.EUR.SP00.A"
)
ATTEMPTS = 3
TIMEOUT_SECONDS = 30
RETRY_SECONDS = 1.0


class EcbError(Exception):
    """Why there is no file for the day."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


# a redirect would store what another address answers
_OPENER = urllib.request.build_opener(_NoRedirect)


def raw_store(env: Env, project: str, object_store: str) -> tuple[Any, str]:
    """An S3 client logged in as `sa-spark` on the running store of `project`, and the raw bucket's name."""
    config = load_platform_config()
    [bucket] = [b for b in config.buckets if b.key == "raw"]
    [user] = [u for u in store_users(env, config) if u.name == "sa-spark"]
    address = StoreCompose(project, get_store(object_store)).s3_address()
    client = s3_client_as(user.name, user.secret, address)
    return client, bucket_name(env, bucket, config)


def object_key(day: date) -> str:
    return f"ecb/_logical_date={day.isoformat()}/exr.csv"


def day_file(s3: Any, bucket: str, day: date, source: str) -> bytes:
    """The file of `day`, its rates checked: the stored one, or what `source` gives, stored once it passes."""
    key = object_key(day)
    # a listing, since the store answers `AccessDenied`, not 404, for a missing object
    if s3.list_objects_v2(Bucket=bucket, Prefix=key, MaxKeys=1).get("KeyCount"):
        data = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
        try:
            window_rates(data, day)
        except ValueError as error:
            raise EcbError(
                f"the stored file s3://{bucket}/{key} is not usable: {error}"
            ) from error
        return data
    data = read_source(source, day)
    try:
        window_rates(data, day)
    except ValueError as error:
        raise EcbError(
            f"{source} did not give the data, nothing stored: {error}"
        ) from error
    s3.put_object(Bucket=bucket, Key=key, Body=data)
    return data


def read_source(source: str, day: date) -> bytes:
    """The bytes of `source`: a URL of the ECB series, asked for the day's window, or a file."""
    if source.startswith(("http://", "https://")):
        return fetch(
            f"{source}?startPeriod={window_start(day)}&endPeriod={day}&format=csvdata"
        )
    try:
        return Path(source).read_bytes()
    except OSError as error:
        raise EcbError(f"cannot read {source}: {error}") from error


def fetch(url: str) -> bytes:
    """The whole body of `url`, asking up to three times when the network or the server fails."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with _OPENER.open(url, timeout=TIMEOUT_SECONDS) as response:
                if response.status != 200:
                    raise EcbError(f"{url} answered {response.status}")
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code < 500:
                raise EcbError(f"{url} answered {error.code}") from error
            why = f"it answered {error.code}"
        # a body shorter than announced raises HTTPException, the rest OSError
        except (OSError, http.client.HTTPException) as error:
            why = str(error) or type(error).__name__
        if attempt < ATTEMPTS:
            time.sleep(attempt * RETRY_SECONDS)
    raise EcbError(f"no answer from {url} after {ATTEMPTS} tries: {why}")
