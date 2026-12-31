from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from helpers import bake_ok, new_project


@dataclass(frozen=True)
class Platform:
    """A Postgres of the session's own, after `up` ran twice on an empty volume."""

    project: str
    first_up: str
    second_up: str


@pytest.fixture(scope="session")
def postgres() -> Iterator[Platform]:
    project = new_project()
    try:
        first = bake_ok("up", project=project)
        yield Platform(project, first, bake_ok("up", project=project))
    finally:
        bake_ok("down", "--volumes", project=project)
