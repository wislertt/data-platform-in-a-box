"""A `docker` whose volumes are folders, for tests that need no Docker."""

import json
import os
import subprocess
import sys
import tarfile
import time
from pathlib import Path

from tests import fake_docker_command
from tests.fake_docker_command import PROJECT_LABEL, VOLUME_LABEL, tar_of
from tests.helpers import REPO, bake_env, run_bake

__all__ = ["FakeDocker", "tar_of"]


class FakeDocker:
    """A `docker` first on PATH, its volumes, containers and faults set by the test."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        (folder / "volumes").mkdir(parents=True)
        (folder / "docker").write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{fake_docker_command.__file__}" "{folder}" "$@"\n'
        )
        (folder / "docker").chmod(0o755)

    def add_volume(
        self, name: str, content: str = "", labels: dict[str, str] | None = None
    ) -> None:
        volume = self.folder / "volumes" / name
        volume.mkdir()
        (volume / "labels").write_text(json.dumps(labels or {}))
        (volume / "content").write_bytes(tar_of(content))

    def add_project_volume(self, project: str, key: str, content: str = "") -> str:
        name = f"{project}_{key}"
        self.add_volume(name, content, {PROJECT_LABEL: project, VOLUME_LABEL: key})
        return name

    def volumes(self) -> list[str]:
        return sorted(path.name for path in (self.folder / "volumes").iterdir())

    def content(self, name: str) -> str:
        with tarfile.open(self.folder / "volumes" / name / "content") as tar:
            found = tar.extractfile("day")
            assert found is not None
            return found.read().decode()

    def start_core(self) -> None:
        (self.folder / "containers").touch()

    def core_runs(self) -> bool:
        return (self.folder / "containers").exists()

    def hold(self, volume: str) -> None:
        """Have a container of no project use `volume`."""
        (self.folder / "held").write_text(volume)

    def hold_on(self, words: str, volume: str) -> None:
        """Have a container take `volume` just as the command that holds `words` starts."""
        (self.folder / "hold-on").write_text(words)
        (self.folder / "hold-next").write_text(volume)

    def let_go(self) -> None:
        """End what `hold` started."""
        (self.folder / "held").unlink()

    def run(self, *args: str) -> None:
        """Run a `docker` command of the user's, outside `bake`."""
        subprocess.run([self.folder / "docker", *args], check=True)

    def go_offline(self) -> None:
        (self.folder / "offline").touch()

    def fail_on(self, words: str) -> None:
        """Fail each command that holds `words`, until `work_again`."""
        (self.folder / "fail").write_text(words)

    def work_again(self) -> None:
        (self.folder / "fail").unlink()

    def start_core_on(self, words: str) -> None:
        """Have the core start while the command that holds `words` runs."""
        (self.folder / "start").write_text(words)

    def pause_on(self, words: str) -> None:
        """Have each command that holds `words` wait for `resume`."""
        (self.folder / "pause").write_text(words)

    def wait_until_paused(self, process: subprocess.Popen[str] | None = None) -> None:
        """Wait for the pause: as long as `process` runs, or 30 seconds without one."""
        waited = 0
        while not (self.folder / "paused").exists():
            if process.poll() is not None if process else waited == 600:
                raise AssertionError("no command reached the pause")
            waited += 1
            time.sleep(0.05)

    def resume(self) -> None:
        (self.folder / "pause").unlink()

    def settings(self, project: str, **env: str) -> dict[str, str]:
        """The environment of `bake`; a HOME of its own keeps the lock per project apart from another test run's."""
        path = f"{self.folder}{os.pathsep}{os.environ['PATH']}"
        home = {"HOME": str(self.folder)}
        return {"ENV": "d", "COMPOSE_PROJECT_NAME": project, "PATH": path} | home | env

    def bake(self, project: str, *args: str, **env: str) -> tuple[int, str]:
        return run_bake(*args, env=self.settings(project, **env))

    def start_bake(self, project: str, *args: str, **env: str) -> subprocess.Popen[str]:
        return subprocess.Popen(
            ["bake", *args],
            cwd=REPO,
            env=bake_env(self.settings(project, **env)),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
