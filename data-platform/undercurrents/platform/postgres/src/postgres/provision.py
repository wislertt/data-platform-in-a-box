from collections.abc import Sequence
from dataclasses import dataclass

from platform_kit.naming import PostgresPrincipal

from postgres.compose import SUPERUSER, PostgresCompose, PsqlError, local_secret

# Polaris's relational-jdbc store lives in this schema of its database
DATABASE_SCHEMAS = {"polaris": "polaris_schema"}


@dataclass(frozen=True)
class Change:
    """One thing `up` makes sure of."""

    message: str
    # returns a row when nothing is left to do
    in_place: str
    apply: str
    database: str = SUPERUSER


def changes(principals: Sequence[PostgresPrincipal]) -> list[Change]:
    """The roles, databases, schemas and read grants `principals` need, in the order to make them."""
    owners = {p.owns: p.name for p in principals if p.owns}
    roles = [
        Change(
            f"created role {p.name}",
            f"select 1 from pg_roles where rolname = '{p.name}'",
            # on an error psql prints a piece of the statement and the server logs it, password and all
            "\\set VERBOSITY terse\n"
            "set log_min_error_statement = panic;\n"
            f"create role {p.name} login password '{local_secret(p.name)}';",
        )
        for p in principals
    ]
    databases = [
        Change(
            f"created database {database}",
            f"select 1 from pg_database where datname = '{database}'",
            f"create database {database} owner {owner};",
        )
        for database, owner in owners.items()
    ]
    schemas = [
        Change(
            f"created schema {database}.{schema}",
            f"select 1 from pg_namespace where nspname = '{schema}'",
            f"create schema {schema} authorization {owners[database]};",
            database,
        )
        for database, schema in DATABASE_SCHEMAS.items()
        if database in owners
    ]
    grants = [
        change
        for p in principals
        if p.reads
        for change in _read_grants(p.name, owners[p.reads], p.reads)
    ]
    return roles + databases + schemas + grants


def _read_grants(reader: str, owner: str, database: str) -> list[Change]:
    """`reader` reads every table of schema `public`, those `owner` has and those it creates later."""
    return [
        Change(
            f"granted {reader} select on the tables {owner} creates in {database}",
            "select 1 from pg_default_acl d, aclexplode(d.defaclacl) a"
            f" where d.defaclrole = '{owner}'::regrole"
            " and d.defaclnamespace = 'public'::regnamespace"
            f" and a.grantee = '{reader}'::regrole and a.privilege_type = 'SELECT'",
            f"alter default privileges for role {owner} in schema public"
            f" grant select on tables to {reader};",
            database,
        ),
        Change(
            f"granted {reader} select on the existing tables of {database}",
            "select 1 where not exists (select 1 from pg_class"
            " where relnamespace = 'public'::regnamespace"
            " and relkind in ('r', 'p', 'v', 'm', 'f')"
            f" and not has_table_privilege('{reader}', oid, 'select'))",
            f"grant select on all tables in schema public to {reader};",
            database,
        ),
    ]


def provision(
    postgres: PostgresCompose, principals: Sequence[PostgresPrincipal]
) -> list[str]:
    """Make whatever is missing for `principals` and return what was made; nothing on a second run."""
    made = []
    for change in changes(principals):
        found = postgres.psql(
            f"{change.in_place} limit 1;\n",
            "--tuples-only",
            "--no-align",
            database=change.database,
        )
        if found:
            continue
        try:
            postgres.psql(change.apply, database=change.database)
        except PsqlError as error:
            raise PsqlError(f"{change.message} failed: {error}") from None
        made.append(change.message)
    return made
