import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from platform_kit.compose import Env

PLATFORM_FILE = Path(__file__).parent / "platform.yaml"
BUSINESS_UNIT_CODE = re.compile(r"[a-z][a-z0-9]{2}")
BUCKET_SUFFIX = re.compile(r"[a-z0-9]{4}")


@dataclass(frozen=True)
class BusinessUnit:
    code: str
    name: str


@dataclass(frozen=True)
class Bucket:
    prefix: str
    platform: str | None = None

    @property
    def key(self) -> str:
        """The bucket's name in a grant: `<prefix>[-<platform>]`."""
        return f"{self.prefix}-{self.platform}" if self.platform else self.prefix


@dataclass(frozen=True)
class PolarisPrincipal:
    name: str
    write: tuple[str, ...] = ()
    read: tuple[str, ...] = ()
    table_drop: bool = False


@dataclass(frozen=True)
class StorePrincipal:
    name: str
    write: tuple[str, ...] = ()
    vends: tuple[str, ...] = ()


@dataclass(frozen=True)
class PostgresPrincipal:
    name: str
    owns: str | None = None
    reads: str | None = None


@dataclass(frozen=True)
class PlatformConfig:
    business_unit: BusinessUnit
    bucket_suffix: str
    buckets: list[Bucket]
    catalog: str
    namespaces: tuple[str, ...]
    polaris_principals: tuple[PolarisPrincipal, ...]
    store_principals: tuple[StorePrincipal, ...]
    postgres_principals: tuple[PostgresPrincipal, ...]


def _check_known(who: str, kind: str, names: list[str], known: set[str]) -> None:
    for name in names:
        if name not in known:
            raise ValueError(f"{who} grants on unknown {kind} {name!r}")


def load_platform_config(path: Path = PLATFORM_FILE) -> PlatformConfig:
    raw = yaml.safe_load(path.read_text())
    business_unit = BusinessUnit(**raw["business_unit"])
    if not BUSINESS_UNIT_CODE.fullmatch(business_unit.code):
        raise ValueError(
            f"business unit code {business_unit.code!r} must be 3 lowercase"
            " characters starting with a letter"
        )
    suffix = str(raw["bucket_suffix"])
    if not BUCKET_SUFFIX.fullmatch(suffix):
        raise ValueError(
            f"bucket suffix {suffix!r} must be 4 lowercase letters or digits"
        )
    buckets = [Bucket(**bucket) for bucket in raw["buckets"]]
    bucket_keys = {bucket.key for bucket in buckets}
    namespaces = tuple(raw["namespaces"])
    for namespace in namespaces:
        if namespace not in bucket_keys:
            raise ValueError(f"namespace {namespace!r} has no bucket of its name")
    principals = raw["principals"]
    polaris = []
    for name, grant in principals["polaris"].items():
        write, read = grant.get("write", []), grant.get("read", [])
        _check_known(name, "namespace", write + read, set(namespaces))
        table_drop = grant.get("table_drop", False)
        polaris.append(PolarisPrincipal(name, tuple(write), tuple(read), table_drop))
    store = []
    for name, grant in principals["store"].items():
        write, vends = grant.get("write", []), grant.get("vends", [])
        written = [target.split("/")[0] for target in write]
        _check_known(name, "bucket", written + vends, bucket_keys)
        store.append(StorePrincipal(name, tuple(write), tuple(vends)))
    return PlatformConfig(
        business_unit=business_unit,
        bucket_suffix=suffix,
        buckets=buckets,
        catalog=raw["catalog"],
        namespaces=namespaces,
        polaris_principals=tuple(polaris),
        store_principals=tuple(store),
        postgres_principals=tuple(
            PostgresPrincipal(name, **grant)
            for name, grant in principals["postgres"].items()
        ),
    )


def bucket_name(env: Env, bucket: Bucket, config: PlatformConfig) -> str:
    """`bkt-<env>-<bu>-<prefix>[-<platform>]-<suffix>`, from the architecture's naming."""
    parts = [
        "bkt",
        env,
        config.business_unit.code,
        bucket.prefix,
        *([bucket.platform] if bucket.platform else []),
        config.bucket_suffix,
    ]
    return "-".join(parts)


def platform_buckets(env: Env, config: PlatformConfig | None = None) -> list[str]:
    """The name of every bucket the platform creates in `env`, in config order."""
    config = config or load_platform_config()
    return [bucket_name(env, bucket, config) for bucket in config.buckets]
