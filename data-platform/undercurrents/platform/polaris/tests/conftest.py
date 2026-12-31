from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from helpers import REPO, bake_ok, new_project


@dataclass(frozen=True)
class Platform:
    """A core of the session's own, after the root's `up` ran twice on empty volumes."""

    project: str
    first_up: str
    second_up: str


@pytest.fixture(scope="session")
def platform() -> Iterator[Platform]:
    project = new_project()
    try:
        first = bake_ok("up", project=project, cwd=REPO)
        yield Platform(project, first, bake_ok("up", project=project, cwd=REPO))
    finally:
        bake_ok("down", "--volumes", project=project, cwd=REPO)
