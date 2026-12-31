from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from object_store.store import ObjectStore
from object_store.users import StoreUser

WRONG_LOGIN = {"InvalidAccessKeyId", "SignatureDoesNotMatch"}


def s3_client(store: ObjectStore, s3_address: str) -> Any:
    """S3 as the store's root user."""
    return s3_client_as(store.root_user, store.root_secret, s3_address)


def s3_client_as(user: str, secret: str, s3_address: str) -> Any:
    return boto3.client(
        "s3",
        endpoint_url=f"http://{s3_address}",
        aws_access_key_id=user,
        aws_secret_access_key=secret,
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 2}),
    )


def can_log_in(user: StoreUser, s3_address: str) -> bool:
    """Whether the store knows `user` with its secret, whatever its policy allows."""
    try:
        s3_client_as(user.name, user.secret, s3_address).list_buckets()
    except ClientError as error:
        code = error.response["Error"]["Code"]
        if code in WRONG_LOGIN:
            return False
        if code != "AccessDenied":
            raise
    return True


def create_buckets(s3: Any, names: list[str]) -> list[str]:
    """Create each bucket in `names` that does not exist yet, and return the ones created."""
    existing = {bucket["Name"] for bucket in s3.list_buckets()["Buckets"]}
    created = [name for name in names if name not in existing]
    for name in created:
        s3.create_bucket(Bucket=name)
    return created
