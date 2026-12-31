"""The catalog, its namespaces, principals and grants from `platform.yaml`; a second run changes nothing."""

from collections.abc import Iterator
from typing import Any

from object_store import IN_NETWORK_S3_ENDPOINT
from platform_kit.compose import Env
from platform_kit.naming import (
    Bucket,
    PlatformConfig,
    PolarisPrincipal,
    bucket_name,
)

from polaris.api import PolarisApi, PolarisError, token
from polaris.compose import ROOT, local_secret

# the object store's region, which Polaris signs with
REGION = "us-east-1"
CATALOG_PROPERTIES = {
    # each namespace lives in its own bucket, outside the catalog's base location
    "polaris.config.namespace-custom-location.enabled": "true",
    # Trino's DROP TABLE asks for a purge, which Polaris refuses by default
    "polaris.config.drop-with-purge.enabled": "true",
}
READ = (
    "NAMESPACE_READ_PROPERTIES",
    "TABLE_LIST",
    "TABLE_READ_PROPERTIES",
    "TABLE_READ_DATA",
)
WRITE = (*READ, "TABLE_CREATE", "TABLE_WRITE_PROPERTIES", "TABLE_WRITE_DATA")
MANAGEMENT = "/api/management/v1"

UNAUTHORIZED = 401
FORBIDDEN = 403

# a grant as Polaris's API spells it, which for a table also has its name
Grant = dict[str, Any]


def setup(url: str, config: PlatformConfig, env: Env) -> list[str]:
    """Make whatever the catalog lacks and return what was made or changed."""
    api = PolarisApi(url, ROOT, local_secret(ROOT))
    locations = {
        namespace: f"s3://{bucket_name(env, Bucket(namespace), config)}/"
        for namespace in config.namespaces
    }
    changes = list(_catalog(api, config.catalog, locations))
    for namespace, location in locations.items():
        changes += _namespace(api, config.catalog, namespace, location)
    for principal in config.polaris_principals:
        changes += _principal(api, principal)
        changes += _grants(api, config.catalog, principal)
    return changes


def _catalog(api: PolarisApi, name: str, locations: dict[str, str]) -> Iterator[str]:
    storage = {
        "storageType": "S3",
        "allowedLocations": sorted(locations.values()),
        "endpoint": IN_NETWORK_S3_ENDPOINT,
        "stsEndpoint": IN_NETWORK_S3_ENDPOINT,
        "pathStyleAccess": True,
        "region": REGION,
    }
    properties = {"default-base-location": locations["raw"], **CATALOG_PROPERTIES}
    path = f"{MANAGEMENT}/catalogs/{name}"
    current = api.find(path)
    if current is None:
        catalog = {
            "name": name,
            "type": "INTERNAL",
            "properties": properties,
            "storageConfigInfo": storage,
        }
        try:
            api.call("POST", f"{MANAGEMENT}/catalogs", {"catalog": catalog})
        except PolarisError as error:
            if error.status != FORBIDDEN:
                raise
            raise PolarisError(
                f"{error}. Polaris's bootstrap stopped before it gave root its grants."
                " Run `drop schema polaris_schema cascade` in the `polaris` database,"
                " then `bake up`; `bake down --volumes` would delete the payments too.",
                error.status,
            ) from None
        yield f"created catalog {name}"
        return
    have = current["storageConfigInfo"]
    stale_storage = any(
        sorted(have.get(key, [])) != value
        if key == "allowedLocations"
        else have.get(key) != value
        for key, value in storage.items()
    )
    if stale_storage or not properties.items() <= current["properties"].items():
        api.call(
            "PUT",
            path,
            {
                "currentEntityVersion": current["entityVersion"],
                "properties": {**current["properties"], **properties},
                "storageConfigInfo": storage,
            },
        )
        yield f"updated catalog {name}"


def _namespace(
    api: PolarisApi, catalog: str, namespace: str, location: str
) -> Iterator[str]:
    path = f"/api/catalog/v1/{catalog}/namespaces"
    current = api.find(f"{path}/{namespace}")
    if current is None:
        body = {"namespace": [namespace], "properties": {"location": location}}
        api.call("POST", path, body)
        yield f"created namespace {namespace}"
    elif current["properties"].get("location", "").rstrip("/") != location.rstrip("/"):
        api.call(
            "POST",
            f"{path}/{namespace}/properties",
            {"updates": {"location": location}},
        )
        yield f"set the location of namespace {namespace}"


def _can_log_in(api: PolarisApi, name: str) -> bool:
    try:
        token(api.url, name, local_secret(name))
    except PolarisError as error:
        if error.status != UNAUTHORIZED:
            raise
        return False
    return True


def _principal(api: PolarisApi, principal: PolarisPrincipal) -> Iterator[str]:
    name = principal.name
    path = f"{MANAGEMENT}/principals/{name}"
    if api.find(path) is None:
        # the answer holds a generated secret, which the reset below replaces
        api.call("POST", f"{MANAGEMENT}/principals", {"principal": {"name": name}})
        yield f"created principal {name}"
    if not _can_log_in(api, name):
        credentials = {"clientId": name, "clientSecret": local_secret(name)}
        api.call("POST", f"{path}/reset", credentials)
        yield f"set the login of principal {name}"


def _wanted_grants(principal: PolarisPrincipal) -> list[Grant]:
    write = (*WRITE, "TABLE_DROP") if principal.table_drop else WRITE
    return [
        {"type": "catalog", "privilege": "NAMESPACE_LIST"},
        *(
            {"type": "namespace", "namespace": [namespace], "privilege": privilege}
            for namespaces, privileges in (
                (principal.write, write),
                (principal.read, READ),
            )
            for namespace in namespaces
            for privilege in privileges
        ),
    ]


def _scope(grant: Grant, catalog: str) -> str:
    """What `grant` is on, for example `raw` or `raw.ecb_rates`."""
    names = [value for key, value in grant.items() if key.endswith("Name")]
    return ".".join([*grant.get("namespace", ()), *names]) or catalog


def _grants(
    api: PolarisApi, catalog: str, principal: PolarisPrincipal
) -> Iterator[str]:
    """One principal role and one catalog role per principal, holding its grants."""
    name = principal.name
    role, catalog_role = f"pr-{name}", f"cr-{name}"
    principal_roles = f"{MANAGEMENT}/principal-roles"
    catalog_roles = f"{MANAGEMENT}/catalogs/{catalog}/catalog-roles"

    if api.find(f"{principal_roles}/{role}") is None:
        api.call("POST", principal_roles, {"principalRole": {"name": role}})
        yield f"created principal role {role}"
    assigned = f"{MANAGEMENT}/principals/{name}/principal-roles"
    if role not in _names(api, assigned):
        api.call("PUT", assigned, {"principalRole": {"name": role}})
        yield f"assigned principal role {role} to {name}"

    if api.find(f"{catalog_roles}/{catalog_role}") is None:
        api.call("POST", catalog_roles, {"catalogRole": {"name": catalog_role}})
        yield f"created catalog role {catalog_role}"
    assigned = f"{principal_roles}/{role}/catalog-roles/{catalog}"
    if catalog_role not in _names(api, assigned):
        api.call("PUT", assigned, {"catalogRole": {"name": catalog_role}})
        yield f"assigned catalog role {catalog_role} to {role}"

    path = f"{catalog_roles}/{catalog_role}/grants"
    have: list[Grant] = api.call("GET", path)["grants"]
    wanted = _wanted_grants(principal)
    for grant in wanted:
        if grant not in have:
            api.call("PUT", path, {"grant": grant})
            yield f"granted {grant['privilege']} on {_scope(grant, catalog)} to {name}"
    # a narrowed `platform.yaml` must narrow a used catalog too
    for grant in have:
        if grant not in wanted:
            api.call("POST", path, {"grant": grant})
            yield (
                f"revoked {grant['privilege']} on {_scope(grant, catalog)} from {name}"
            )


def _names(api: PolarisApi, path: str) -> set[str]:
    return {role["name"] for role in api.call("GET", path)["roles"]}
