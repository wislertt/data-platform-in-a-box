from typing import Any
from urllib.parse import urlsplit

from trino import dbapi
from trino.exceptions import Error, HttpError, TrinoQueryError

CATALOG = "pay"


class TrinoError(Exception):
    """What Trino said when a statement failed."""


def root_cause(error: TrinoQueryError) -> str:
    """Why `error` happened, which its own message often leaves out, such as a refused write."""
    info: dict[str, Any] = error.failure_info or {}
    while info.get("cause"):
        info = info["cause"]
    said = info.get("message")
    return "" if said in (None, error.message) else f" ({said})"


def run_query(url: str, sql: str) -> dict[str, list[Any]]:
    """Run one statement on the Trino at `url`, as `{"columns": [...], "rows": [[...]]}`."""
    address = urlsplit(url)
    # legacy_primitive_types keeps decimals, dates and timestamps as the text Trino sent
    with dbapi.connect(
        host=address.hostname,
        port=address.port,
        user="bake",
        catalog=CATALOG,
        legacy_primitive_types=True,
    ) as connection:
        cursor = connection.cursor()
        try:
            cursor.execute(sql.strip().rstrip(";"))
            rows = cursor.fetchall()
        except TrinoQueryError as error:
            raise TrinoError(
                f"{error.error_name}: {error.message}{root_cause(error)}"
            ) from None
        except (Error, HttpError) as error:
            raise TrinoError(str(error)) from None
        columns = [column[0] for column in cursor.description or []]
    return {"columns": columns, "rows": [list(row) for row in rows]}
