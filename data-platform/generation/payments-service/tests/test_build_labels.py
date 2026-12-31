"""The leaf's `simulate` and `finish-day` as far as their Go build, in a dry run."""

from pathlib import Path

import pytest

from tests.helpers import run_bake

LEAF = Path(__file__).parent.parent


@pytest.mark.parametrize("command", [("simulate", "--seed", "1"), ("finish-day",)])
def test_the_go_build_carries_the_compose_labels(command: tuple[str, ...]) -> None:
    code, output = run_bake(
        *("-C", str(LEAF), "-n", *command, "--logical-date", "2026-01-01"),
        env={"COMPOSE_PROJECT_NAME": "mine"},
    )
    assert code == 0, output
    [build] = [line for line in output.splitlines() if "go build" in line]
    assert "--label com.docker.compose.project=mine " in build, output
    assert "--label com.docker.compose.service=payments-build " in build, output
    assert "--label com.docker.compose.oneoff=True " in build, output
