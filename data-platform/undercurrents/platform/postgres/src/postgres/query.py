import uuid
from typing import Any

from postgres.compose import PostgresCompose, PsqlError

DATABASE = "payments"
USER = "sa_payments"
INTEGERS = {"smallint", "integer", "bigint", "oid"}
FLOATS = {"real", "double precision"}


def run_query(postgres: PostgresCompose, sql: str) -> dict[str, list[Any]]:
    """Run one statement in `payments` as `sa_payments`, as `{"columns": [...], "rows": [[...]]}`."""
    statement = sql.strip().rstrip(";")
    _check_one_statement(postgres, statement)
    null = uuid.uuid4().hex

    def psql(script: str) -> list[str]:
        printed = postgres.psql(
            script,
            "--tuples-only",
            "--no-align",
            "--field-separator-zero",
            "--record-separator-zero",
            "--pset",
            f"null={null}",
            database=DATABASE,
            user=USER,
        )
        return printed.split("\0")[:-1]

    described = psql(f"{statement}\n\\gdesc\n")
    columns, types = described[::2], described[1::2]
    values = psql(f"{statement}\n;\n")
    width = len(columns)
    rows = (
        [values[i : i + width] for i in range(0, len(values), width)] if width else []
    )
    return {
        "columns": columns,
        "rows": [
            [_typed(v, t, null) for v, t in zip(row, types, strict=True)]
            for row in rows
        ],
    }


def _check_one_statement(postgres: PostgresCompose, statement: str) -> None:
    """Raise unless `psql` reads `statement` as one whole statement; nothing in it takes effect."""
    whole = uuid.uuid4().hex
    refused = 'each --sql takes one complete statement, with no ";" before its end'
    # psql sends at each `;` that ends a statement, and the leading comma makes what it sends a syntax error
    # \restrict keeps psql's own commands, such as \r and \!, out of the statement
    script = (
        f"\\restrict {whole}\n,\n{statement}\n"
        f"\\unrestrict {whole}\n\\echo {whole}\n\\r\n"
    )
    try:
        printed = postgres.psql(script, database=DATABASE, user=USER)
    except PsqlError as error:
        if 'syntax error at or near ","' in str(error):
            raise PsqlError(refused) from None
        raise
    if printed.strip() != whole:
        raise PsqlError(refused)


def _typed(value: str, sql_type: str, null: str) -> str | int | float | bool | None:
    if value == null:
        return None
    if sql_type in INTEGERS:
        return int(value)
    if sql_type in FLOATS:
        return float(value)
    if sql_type == "boolean":
        return value == "t"
    return value
