"""`bake handoff` against a fake `docker` whose volumes are files: a dry run changes nothing, and a load that cannot finish removes nothing; needs no Docker."""

import json
import os
from pathlib import Path

import pytest

from tests.helpers import run_bake

PROJECT = "dpbox-test"
OLD = "dpbox-test_old"
FAKE_DOCKER = """\
#!/bin/sh
cd "$(dirname "$0")" || exit 1
case "$*" in
"ps "*) cat containers ;;
"compose "*" down") : >containers ;;
"volume ls "*) for name in $(ls volumes); do echo "$name $(cat "volumes/$name")"; done ;;
"volume rm "*) rm "volumes/$3" ;;
"volume create "*) echo "${*##*=}" >"volumes/$3" ;;
"run "*)
    if [ -e offline ]; then
        echo "no such host" >&2
        exit 125
    fi
    case "$*" in *" -xf "*) cat >/dev/null ;; esac
    ;;
*)
    echo "fake docker: $*" >&2
    exit 64
    ;;
esac
"""


class FakeDocker:
    """A `docker` first on PATH, holding PROJECT's one volume, OLD."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        (folder / "volumes").mkdir(parents=True)
        (folder / "volumes" / OLD).write_text("old\n")
        (folder / "containers").touch()
        (folder / "docker").write_text(FAKE_DOCKER)
        (folder / "docker").chmod(0o755)

    def volumes(self) -> list[str]:
        return sorted(path.name for path in (self.folder / "volumes").iterdir())

    def start_core(self) -> None:
        (self.folder / "containers").write_text("c0ffee\n")

    def core_runs(self) -> bool:
        return bool((self.folder / "containers").read_text())

    def go_offline(self) -> None:
        (self.folder / "offline").touch()

    def bake(self, *args: str) -> tuple[int, str]:
        path = f"{self.folder}{os.pathsep}{os.environ['PATH']}"
        env = {"ENV": "d", "COMPOSE_PROJECT_NAME": PROJECT, "PATH": path}
        return run_bake(*args, env=env)


@pytest.fixture
def docker(tmp_path: Path) -> FakeDocker:
    return FakeDocker(tmp_path / "fake-docker")


@pytest.fixture
def saved(tmp_path: Path) -> Path:
    """A folder as `bake handoff save` writes it, for the volumes `data` and `store`."""
    folder = tmp_path / "saved"
    folder.mkdir()
    keys = ["data", "store"]
    for key in keys:
        (folder / f"{key}.tar").touch()
    volumes = {key: f"{PROJECT}_{key}" for key in keys}
    manifest = {"project": PROJECT, "volumes": volumes}
    (folder / "volumes.json").write_text(json.dumps(manifest))
    return folder


def test_load_replaces_the_projects_volumes(docker: FakeDocker, saved: Path) -> None:
    code, output = docker.bake("handoff", "load", "--from", str(saved))

    assert code == 0, output
    assert docker.volumes() == [f"{PROJECT}_data", f"{PROJECT}_store"]


def test_a_dry_run_load_names_what_it_would_replace_and_keeps_the_volumes(
    docker: FakeDocker, saved: Path
) -> None:
    docker.go_offline()

    code, output = docker.bake("-n", "handoff", "load", "--from", str(saved))

    assert code == 0, output
    assert docker.volumes() == [OLD]
    assert f"docker volume rm {OLD}" in output
    assert f"docker volume create {PROJECT}_data" in output
    assert "would load volumes data, store" in output


def test_a_dry_run_save_names_what_it_would_write_and_leaves_the_core_running(
    docker: FakeDocker, tmp_path: Path
) -> None:
    docker.start_core()
    docker.go_offline()
    to = tmp_path / "new"

    code, output = docker.bake("-n", "handoff", "save", "--to", str(to))

    assert code == 0, output
    assert docker.core_runs()
    assert not to.exists()
    assert f"{OLD}:/volume:ro" in output
    assert f"> {to / 'old.tar'}" in output
    assert "would save volumes old" in output


def test_a_load_whose_image_cannot_be_fetched_keeps_the_volumes(
    docker: FakeDocker, saved: Path
) -> None:
    docker.go_offline()

    code, output = docker.bake("handoff", "load", "--from", str(saved))

    assert code == 1
    assert "no such host" in output
    assert "Traceback" not in output
    assert docker.volumes() == [OLD]


@pytest.mark.parametrize("options", [[], ["-n"]])
def test_a_load_that_lacks_an_archive_names_it_and_keeps_the_volumes(
    docker: FakeDocker, saved: Path, options: list[str]
) -> None:
    (saved / "store.tar").unlink()

    code, output = docker.bake(*options, "handoff", "load", "--from", str(saved))

    assert code == 1
    assert "store.tar" in output
    assert "Traceback" not in output
    assert docker.volumes() == [OLD]
