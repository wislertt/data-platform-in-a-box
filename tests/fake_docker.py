"""A `docker` whose volumes are folders, for tests that need no Docker; run as a script it is that `docker`."""

import io
import json
import os
import subprocess
import sys
import tarfile
import time
from itertools import pairwise
from pathlib import Path

from tests.helpers import REPO, run_bake

PROJECT_LABEL = "com.docker.compose.project"
VOLUME_LABEL = "com.docker.compose.volume"


def tar_of(content: str) -> bytes:
    """What `tar -cf - .` writes for a volume holding one file, `day`."""
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        info = tarfile.TarInfo("day")
        info.size = len(content)
        tar.addfile(info, io.BytesIO(content.encode()))
    return data.getvalue()


class FakeDocker:
    """A `docker` first on PATH, its volumes, containers and faults set by the test."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        (folder / "volumes").mkdir(parents=True)
        (folder / "docker").write_text(
            f'#!/bin/sh\nPYTHONPATH="{REPO}" exec "{sys.executable}" "{__file__}" "{folder}" "$@"\n'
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

    def wait_until_paused(self) -> None:
        for _ in range(600):
            if (self.folder / "paused").exists():
                return
            time.sleep(0.05)
        raise AssertionError("no command reached the pause")

    def resume(self) -> None:
        (self.folder / "pause").unlink()

    def settings(self, project: str, **env: str) -> dict[str, str]:
        path = f"{self.folder}{os.pathsep}{os.environ['PATH']}"
        return {"ENV": "d", "COMPOSE_PROJECT_NAME": project, "PATH": path} | env

    def bake(self, project: str, *args: str, **env: str) -> tuple[int, str]:
        return run_bake(*args, env=self.settings(project, **env))

    def start_bake(self, project: str, *args: str, **env: str) -> subprocess.Popen[str]:
        return subprocess.Popen(
            ["bake", *args],
            cwd=REPO,
            env=os.environ | self.settings(project, **env),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )


def option(args: list[str], name: str, start: str) -> str | None:
    """The value of the option `name` that starts with `start`, without that start."""
    for flag, value in pairwise(args):
        if flag == name and value.startswith(start):
            return value.removeprefix(start)
    return None


def fail(message: str) -> None:
    sys.exit(f"fake docker: {message}")


def list_volumes(volumes: Path, args: list[str]) -> None:
    project = option(args, "--filter", f"label={PROJECT_LABEL}=")
    for volume in sorted(volumes.iterdir()):
        labels = json.loads((volume / "labels").read_text())
        if project in (None, labels.get(PROJECT_LABEL)):
            key = f" {labels.get(VOLUME_LABEL, '')}" if project else ""
            print(volume.name + key)


def list_containers(folder: Path, args: list[str]) -> None:
    held = folder / "held"
    volume = option(args, "--filter", "volume=")
    if volume is None and (folder / "containers").exists():
        print("c0ffee")
    if volume is not None and held.exists() and held.read_text() == volume:
        print("beef")


def remove_volume(folder: Path, name: str) -> None:
    held = folder / "held"
    if held.exists() and held.read_text() == name:
        fail(f"{name} is in use")
    volume = folder / "volumes" / name
    for path in volume.iterdir():
        path.unlink()
    volume.rmdir()


def create_volume(volumes: Path, args: list[str]) -> None:
    [name] = [arg for before, arg in pairwise(args) if "--label" not in (before, arg)]
    if (volumes / name).exists():
        return
    (volumes / name).mkdir()
    labels = [arg for arg in args if arg.startswith("com.")]
    (volumes / name / "labels").write_text(
        json.dumps(dict(label.split("=", 1) for label in labels))
    )
    (volumes / name / "content").write_bytes(tar_of(""))


def run_container(folder: Path, args: list[str]) -> None:
    if (folder / "offline").exists():
        fail("no such host")
    mount = option(args, "-v", "")
    if mount is None:
        return
    content = folder / "volumes" / mount.split(":")[0] / "content"
    if "-xf" in args:
        content.write_bytes(sys.stdin.buffer.read())
    else:
        sys.stdout.buffer.write(content.read_bytes())


def main(folder: Path, args: list[str]) -> None:
    line = " ".join(args)

    def hit(fault: str) -> bool:
        path = folder / fault
        return path.exists() and path.read_text() in line

    if hit("pause"):
        (folder / "paused").touch()
        while (folder / "pause").exists():
            time.sleep(0.05)
    if hit("start"):
        (folder / "containers").touch()
    if hit("fail"):
        fail("told to fail")
    match args:
        case ["ps", *_]:
            list_containers(folder, args)
        case ["compose", "--project-name", _, "down", *_]:
            (folder / "containers").unlink(missing_ok=True)
        case ["volume", "ls", *_]:
            list_volumes(folder / "volumes", args)
        case ["volume", "rm", name]:
            remove_volume(folder, name)
        case ["volume", "create", *_]:
            create_volume(folder / "volumes", args[1:])
        case ["run", *_]:
            run_container(folder, args)
        case _:
            fail(line)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2:])
