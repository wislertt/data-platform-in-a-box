from collections.abc import Generator
from contextlib import contextmanager

import typer
from bake import console


class StateError(RuntimeError):
    """The state store refused or failed; the message says why."""


@contextmanager
def exit_on_error[E: Exception](error_type: type[E]) -> Generator[None]:
    """Turn an `error_type` raised inside into its message on stderr and exit code 1."""
    try:
        yield
    except error_type as error:
        console.error(str(error), markup=False)
        raise typer.Exit(1) from error
