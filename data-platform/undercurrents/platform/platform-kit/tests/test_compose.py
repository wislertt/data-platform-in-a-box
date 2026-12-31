import os
from pathlib import Path

import pytest

from platform_kit.compose import Compose


def test_the_compose_command_names_the_project_the_env_file_and_the_compose_file() -> (
    None
):
    compose = Compose("dpbox-d-ab12", Path("/leaf/compose.yaml"), Path("/leaf/.env"))

    assert compose.up_command("postgres") == [
        "docker",
        "compose",
        "--project-name",
        "dpbox-d-ab12",
        "--env-file",
        "/leaf/.env",
        "--file",
        "/leaf/compose.yaml",
        "up",
        "--detach",
        "--wait",
        "postgres",
    ]
    assert compose.down_command(volumes=True)[-2:] == ["down", "--volumes"]


def test_address_adds_env_to_the_process_environment_instead_of_replacing_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    docker = tmp_path / "docker"
    docker.write_text('#!/bin/sh\necho "$KEPT $ADDED"\n')
    docker.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("KEPT", "kept")
    compose = Compose("dpbox-d-ab12", Path("/leaf/compose.yaml"), Path("/leaf/.env"))

    assert compose.address("postgres", 5432, env={"ADDED": "added"}) == "kept added"
