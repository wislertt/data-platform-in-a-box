"""The object store's users and policies, from the store principals of `platform.yaml`."""

from dataclasses import dataclass, field
from typing import Any

from platform_kit.compose import Env
from platform_kit.naming import (
    PlatformConfig,
    StorePrincipal,
    bucket_name,
    load_platform_config,
)

ARN = "arn:aws:s3:::"
WRITE = ["s3:GetObject", "s3:PutObject"]
# what Polaris puts in the credentials it vends, which never hold more than their user does
VEND = ["s3:DeleteObject", "s3:GetObject", "s3:GetObjectVersion", "s3:PutObject"]


@dataclass(frozen=True)
class StoreUser:
    name: str
    secret: str = field(repr=False)
    policy: dict[str, Any]
    vends: bool


def store_secret(name: str) -> str:
    """The fixed throwaway secret of a store user."""
    return f"{name}-local-secret"


def store_users(env: Env, config: PlatformConfig | None = None) -> list[StoreUser]:
    config = config or load_platform_config()
    return [
        StoreUser(p.name, store_secret(p.name), policy(p, env, config), bool(p.vends))
        for p in config.store_principals
    ]


def policy(
    principal: StorePrincipal, env: Env, config: PlatformConfig
) -> dict[str, Any]:
    """The IAM policy that gives `principal` its buckets and keys in `env`, and nothing else."""
    names = {bucket.key: bucket_name(env, bucket, config) for bucket in config.buckets}
    statements: list[dict[str, Any]] = []
    for target in principal.write:
        key, _, keys = target.partition("/")
        statements += _reach(names[key], keys or "*", WRITE)
    for key in principal.vends:
        statements += _reach(names[key], "*", VEND)
    # RustFS lets a user assume a role unless a statement denies it
    effect = "Allow" if principal.vends else "Deny"
    statements.append(_statement(effect, ["sts:AssumeRole"], "*"))
    return {"Version": "2012-10-17", "Statement": statements}


def _statement(effect: str, actions: list[str], resource: str) -> dict[str, Any]:
    return {"Effect": effect, "Action": actions, "Resource": [resource]}


def _allow(actions: list[str], resource: str) -> dict[str, Any]:
    return _statement("Allow", actions, resource)


def _reach(bucket: str, keys: str, actions: list[str]) -> list[dict[str, Any]]:
    """`actions` on the bucket's `keys`, and the listing of those keys only."""
    listing = _allow(["s3:ListBucket"], f"{ARN}{bucket}")
    if keys != "*":
        listing["Condition"] = {"StringLike": {"s3:prefix": [keys]}}
    return [
        _allow(actions, f"{ARN}{bucket}/{keys}"),
        listing,
        _allow(["s3:GetBucketLocation"], f"{ARN}{bucket}"),
    ]
