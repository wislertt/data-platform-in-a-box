from collections.abc import Iterator

import pytest
from helpers import REPO, bake_ok, new_project


@pytest.fixture(scope="module")
def core() -> Iterator[str]:
    """The project of a core of the module's own, on empty volumes."""
    project = new_project()
    try:
        bake_ok("up", project=project, cwd=REPO)
        yield project
    finally:
        # without a Compose file, so it also removes a Trino a failed test left
        bake_ok("down", "--volumes", project=project, cwd=REPO)
