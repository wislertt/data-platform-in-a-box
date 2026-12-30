"""Carry a stopped Compose project's volumes between machines, as one tar archive per volume."""

import json
import shlex
import subprocess
from pathlib import Path

from bake import console

PROJECT_LABEL = "com.docker.compose.project"
VOLUME_LABEL = "com.docker.compose.volume"
ARCHIVE_SUFFIX = ".tar"
MANIFEST = "volumes.json"


class HandoffError(RuntimeError):
    """A handoff refused to run; the message says why."""


def save_volumes(
    project: str, to: Path, image: str, dry_run: bool = False
) -> list[str]:
    """Write every volume of the stopped `project` to `to` as `<volume>.tar`; return the volume names. A dry run prints the commands instead, also while `project` runs."""
    if to.exists() and any(to.iterdir()):
        raise HandoffError(f"{to} is not empty; save to an empty or new folder")
    if not dry_run:
        _refuse_while_running(project, "save")
        to.mkdir(parents=True, exist_ok=True)
    volumes = _volumes(project)
    for key, name in volumes.items():
        command = _tar(image, f"{name}:/volume:ro", "-cf", "-", ".")
        archive = to / f"{key}{ARCHIVE_SUFFIX}"
        if dry_run:
            _echo(command, f"> {shlex.quote(str(archive))}")
            continue
        with archive.open("wb") as stdout:
            subprocess.run(command, stdout=stdout, check=True)
    if dry_run:
        return sorted(volumes)
    manifest = {"project": project, "volumes": volumes}
    (to / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True))
    return sorted(volumes)


def load_volumes(
    project: str, source: Path, image: str, dry_run: bool = False
) -> list[str]:
    """Replace every volume of the stopped `project` with the archives in `source`, under the names they were saved from; return the volume names. A dry run prints the commands instead."""
    manifest = source / MANIFEST
    if not manifest.is_file():
        raise HandoffError(f"no volume archives in {source}")
    saved = json.loads(manifest.read_text())
    volumes = {
        key: _compose_name(name, key, saved["project"], project)
        for key, name in saved["volumes"].items()
    }
    missing = [
        archive.name
        for archive in (source / f"{key}{ARCHIVE_SUFFIX}" for key in sorted(volumes))
        if not archive.is_file()
    ]
    if missing:
        raise HandoffError(f"{source} lacks {', '.join(missing)}; no volume removed")
    _refuse_while_running(project, "load")
    _require_image(image, dry_run)
    for name in _volumes(project).values():
        _change(["docker", "volume", "rm", name], dry_run)
    for key, name in sorted(volumes.items()):
        _change(
            ["docker", "volume", "create", name]
            + ["--label", f"{PROJECT_LABEL}={project}"]
            + ["--label", f"{VOLUME_LABEL}={key}"],
            dry_run,
        )
        command = _tar(image, f"{name}:/volume", "-xf", "-")
        archive = source / f"{key}{ARCHIVE_SUFFIX}"
        if dry_run:
            _echo(command, f"< {shlex.quote(str(archive))}")
            continue
        with archive.open("rb") as stdin:
            subprocess.run(command, stdin=stdin, check=True)
    return sorted(volumes)


def _change(command: list[str], dry_run: bool) -> None:
    """Run a `command` that changes something; a dry run only prints it."""
    if dry_run:
        _echo(command)
        return
    subprocess.run(command, check=True, capture_output=True)


def _echo(command: list[str], redirect: str = "") -> None:
    console.cmd(f"{shlex.join(command)} {redirect}".rstrip(), soft_wrap=True)


def _compose_name(name: str, key: str, saved_project: str, project: str) -> str:
    """The name Compose gives `key` in `project`: its own when the Compose file sets `name:`, else `<project>_<key>`."""
    return f"{project}_{key}" if name == f"{saved_project}_{key}" else name


def _refuse_while_running(project: str, action: str) -> None:
    containers = subprocess.run(
        [
            "docker",
            "ps",
            "--all",
            "--quiet",
            "--filter",
            f"label={PROJECT_LABEL}={project}",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    if containers:
        raise HandoffError(
            f"cannot {action} while Compose project {project} has containers;"
            " stop the core with `bake down` first"
        )


def _require_image(image: str, dry_run: bool) -> None:
    """Run `image` once, which pulls it when it is missing, so a load that cannot use it fails before it removes a volume."""
    command = ["docker", "run", "--rm", image, "true"]
    if dry_run:
        _echo(command)
        return
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode:
        raise HandoffError(f"cannot run {image}; no volume removed\n{result.stderr}")


def _volumes(project: str) -> dict[str, str]:
    """Every volume of `project`, its name by its key in the Compose file."""
    lines = subprocess.run(
        ["docker", "volume", "ls", "--filter", f"label={PROJECT_LABEL}={project}"]
        + ["--format", f'{{{{.Name}}}} {{{{.Label "{VOLUME_LABEL}"}}}}'],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    return {key: name for name, key in (line.split(" ", 1) for line in lines)}


def _tar(image: str, mount: str, *args: str) -> list[str]:
    """`tar` with `args` on the volume `mount` puts at `/volume`, in `image`, streaming the archive on stdin or stdout."""
    return [
        "docker",
        "run",
        "--rm",
        "-i",
        "-v",
        mount,
        image,
        "tar",
        "-C",
        "/volume",
        *args,
    ]
