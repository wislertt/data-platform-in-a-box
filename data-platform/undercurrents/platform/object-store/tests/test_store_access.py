"""What each store user may reach, over S3 and STS with the login a job would hold."""

import json
import subprocess
from typing import Any

import boto3
import pytest
from botocore.exceptions import ClientError
from helpers import LOCAL_AWS_CONFIG, StoreRun, bake_in_project, services

from object_store import StoreUser, store_users
from object_store.buckets import s3_client_as

RAW = "bkt-d-pay-raw-k3f9"
STG = "bkt-d-pay-stg-k3f9"
SITE = "bkt-d-pay-exp-site-k3f9"
REFUSED = "AccessDenied"


def user(name: str) -> StoreUser:
    return next(user for user in store_users("d") if user.name == name)


def s3_as(run: StoreRun, name: str) -> Any:
    return s3_client_as(name, user(name).secret, run.s3_address)


def session(run: StoreRun, name: str, policy: dict[str, Any] | None = None) -> Any:
    """S3 with the short-lived credentials the store gives `name`, cut down to `policy`."""
    sts = boto3.client(
        "sts",
        endpoint_url=f"http://{run.s3_address}",
        aws_access_key_id=name,
        aws_secret_access_key=user(name).secret,
        region_name="us-east-1",
    )
    cut = {"Policy": json.dumps(policy)} if policy else {}
    role = "arn:aws:iam::000000000000:role/any"
    login = sts.assume_role(RoleArn=role, RoleSessionName="test", **cut)["Credentials"]
    return boto3.client(
        "s3",
        endpoint_url=f"http://{run.s3_address}",
        aws_access_key_id=login["AccessKeyId"],
        aws_secret_access_key=login["SecretAccessKey"],
        aws_session_token=login["SessionToken"],
        region_name="us-east-1",
    )


def refusal(call: Any, **arguments: Any) -> str:
    with pytest.raises(ClientError) as refused:
        call(**arguments)
    return refused.value.response["Error"]["Code"]


def round_trip(s3: Any, bucket: str, key: str) -> bytes:
    s3.put_object(Bucket=bucket, Key=key, Body=b"mine")
    return s3.get_object(Bucket=bucket, Key=key)["Body"].read()


def test_a_second_up_reports_no_user_policy_or_grant_change(
    store_run: StoreRun,
) -> None:
    for name in ("sa-polaris", "sa-spark", "sa-site"):
        assert f"store: created user {name}" in store_run.first_up
        assert f"store: wrote policy {name}" in store_run.first_up
        assert f"store: attached policy {name} to user {name}" in store_run.first_up
    printed = [
        line for line in store_run.second_up.splitlines() if line.startswith("store: ")
    ]
    assert printed == ["store: nothing changed"]


def test_sa_spark_writes_reads_and_lists_its_own_keys_in_raw(
    store_run: StoreRun,
) -> None:
    spark = s3_as(store_run, "sa-spark")
    assert round_trip(spark, RAW, "ecb/2026-01-01/rates.zip") == b"mine"
    listed = spark.list_objects_v2(Bucket=RAW, Prefix="ecb/")["Contents"]
    assert "ecb/2026-01-01/rates.zip" in [found["Key"] for found in listed]


@pytest.mark.parametrize(
    ("bucket", "key"),
    [(RAW, "marker"), (RAW, "ecb-other/x"), (STG, "ecb/x"), (SITE, "ecb/x")],
)
def test_sa_spark_is_refused_outside_its_keys(
    store_run: StoreRun, bucket: str, key: str
) -> None:
    store_run.s3.put_object(Bucket=bucket, Key=key, Body=b"kept")
    spark = s3_as(store_run, "sa-spark")
    assert refusal(spark.put_object, Bucket=bucket, Key=key, Body=b"") == REFUSED
    assert refusal(spark.get_object, Bucket=bucket, Key=key) == REFUSED
    assert refusal(spark.delete_object, Bucket=bucket, Key=key) == REFUSED
    assert refusal(spark.list_objects_v2, Bucket=bucket) == REFUSED
    kept = store_run.s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    assert kept == b"kept"


def test_sa_site_writes_and_lists_its_export_bucket(store_run: StoreRun) -> None:
    site = s3_as(store_run, "sa-site")
    assert round_trip(site, SITE, "mart/x.parquet") == b"mine"
    listed = site.list_objects_v2(Bucket=SITE)["Contents"]
    assert "mart/x.parquet" in [found["Key"] for found in listed]


@pytest.mark.parametrize("bucket", [RAW, STG])
def test_sa_site_is_refused_in_the_catalogs_buckets(
    store_run: StoreRun, bucket: str
) -> None:
    site = s3_as(store_run, "sa-site")
    assert refusal(site.put_object, Bucket=bucket, Key="marker", Body=b"") == REFUSED
    assert refusal(site.get_object, Bucket=bucket, Key="marker") == REFUSED
    assert refusal(site.list_objects_v2, Bucket=bucket) == REFUSED


def test_sa_polaris_is_refused_outside_the_catalogs_buckets(
    store_run: StoreRun,
) -> None:
    polaris = s3_as(store_run, "sa-polaris")
    assert round_trip(polaris, STG, "table/x") == b"mine"
    assert refusal(polaris.put_object, Bucket=SITE, Key="x", Body=b"") == REFUSED
    assert refusal(polaris.create_bucket, Bucket="raw-by-polaris") == REFUSED


@pytest.mark.parametrize("name", ["sa-spark", "sa-site"])
def test_a_user_that_vends_nothing_may_not_assume_a_role(
    store_run: StoreRun, name: str
) -> None:
    assert refusal(session, run=store_run, name=name) == REFUSED


def test_a_session_of_sa_polaris_reaches_only_what_it_was_cut_to(
    store_run: StoreRun,
) -> None:
    statement = {
        "Effect": "Allow",
        "Action": ["s3:GetObject"],
        "Resource": [f"arn:aws:s3:::{STG}/cut/*", f"arn:aws:s3:::{SITE}/*"],
    }
    policy = {"Version": "2012-10-17", "Statement": [statement]}
    for bucket, key in ((STG, "cut/x"), (STG, "other/x"), (SITE, "cut/x")):
        store_run.s3.put_object(Bucket=bucket, Key=key, Body=b"kept")
    s3 = session(store_run, "sa-polaris", policy)
    assert s3.get_object(Bucket=STG, Key="cut/x")["Body"].read() == b"kept"
    assert refusal(s3.put_object, Bucket=STG, Key="cut/x", Body=b"") == REFUSED
    assert refusal(s3.get_object, Bucket=STG, Key="other/x") == REFUSED
    assert refusal(s3.get_object, Bucket=SITE, Key="cut/x") == REFUSED


def test_a_job_reaches_the_store_with_its_profile_alone(
    store_run: StoreRun, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AWS_CONFIG_FILE", str(LOCAL_AWS_CONFIG))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(LOCAL_AWS_CONFIG))
    spark = boto3.Session(profile_name="sa-spark").client("s3")
    assert round_trip(spark, RAW, "ecb/by-profile") == b"mine"
    assert refusal(spark.put_object, Bucket=RAW, Key="x", Body=b"") == REFUSED


def test_no_user_secret_is_printed_logged_or_left_in_a_container(
    store_run: StoreRun,
) -> None:
    texts = [store_run.first_up, store_run.second_up, bake_in_project("network")]
    containers = services(store_run.project)
    assert [container["Service"] for container in containers] == ["store"]
    for command in ("logs", "inspect"):
        result = subprocess.run(
            ["docker", command, containers[0]["ID"]],
            capture_output=True,
            text=True,
            check=True,
        )
        texts.append(result.stdout + result.stderr)
    # the message must not show the secret it found
    leaked = sum(user.secret in text for user in store_users("d") for text in texts)
    assert leaked == 0, "a store user's secret shows in output, logs or a container"
