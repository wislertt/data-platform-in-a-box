"""Carry a stopped Compose project's volumes between machines, as one tar archive per volume."""

import fcntl
import json
import os
import re
import shlex
import subprocess
import tarfile
from collections.abc import Generator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from bake import console

PROJECT_LABEL = "com.docker.compose.project"
VOLUME_LABEL = "com.docker.compose.volume"
ARCHIVE_SUFFIX = ".tar"
MANIFEST = "volumes.json"
LOCKS = Path.home() / ".local/state/data-platform-in-a-box"
UNFINISHED = "load-unfinished"
VOLUME_KEY = re.compile(r"[A-Za-z0-9._-]+")
VOLUME_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]+")
TAR_END_BYTES = 1024
CHUNK_BYTES = 1 << 20


class HandoffError(RuntimeError):
    """A handoff refused to run or failed; the message says why."""


class NothingRemovedError(HandoffError):
    """A load stopped before it changed any volume."""


@dataclass(frozen=True)
class Saved:
    """What `save_volumes` wrote: the project, and each volume's name by its key in the Compose file."""

    project: str
    volumes: dict[str, str]


@contextmanager
def exclusive(path: Path, refusal: Exception) -> Generator[None]:
    """Hold the lock on the file or folder `path`, or raise `refusal` when another process holds it; the lock ends with the process."""
    descriptor = os.open(path, os.O_RDONLY)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise refusal from None
        yield
    finally:
        os.close(descriptor)


def save_volumes(
    project: str, to: Path, image: str, dry_run: bool = False
) -> list[str]:
    """Write every volume of the stopped `project` to `to` as `<volume>.tar`; return the volume names. A dry run prints the commands instead, also while `project` runs."""
    if to.exists() and any(to.iterdir()):
        raise HandoffError(f"{to} is not empty; save to an empty or new folder")
    with nullcontext() if dry_run else _project_locked(project):
        if not dry_run:
            _refuse_while_running(project, "save")
        volumes = _volumes(project)
        if _is_marked(project):
            raise HandoffError(_incomplete(project))
        if not volumes:
            raise HandoffError(f"Compose project {project} has no volumes to save")
        if not dry_run:
            to.mkdir(parents=True, exist_ok=True)
        for key, name in volumes.items():
            command = _tar(image, f"{name}:/volume:ro", "-cf", "-", ".")
            archive = to / f"{key}{ARCHIVE_SUFFIX}"
            if dry_run:
                _echo(command, f"> {shlex.quote(str(archive))}")
                continue
            with archive.open("wb") as stdout:
                _docker(command, stdout=stdout)
        if not dry_run:
            _refuse_while_running(project, "save")
            manifest = {"project": project, "volumes": volumes}
            (to / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True))
    return sorted(volumes)


def read_saved(source: Path) -> Saved:
    """What `save_volumes` wrote to `source`; raise HandoffError unless every volume in it can be restored."""
    manifest = source / MANIFEST
    if not manifest.is_file():
        raise HandoffError(f"no volume archives in {source}")
    try:
        content = json.loads(manifest.read_text())
        saved = Saved(content["project"], dict(content["volumes"]))
        valid = all(
            VOLUME_KEY.fullmatch(key) and VOLUME_NAME.fullmatch(name)
            for key, name in [("project", saved.project), *saved.volumes.items()]
        )
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise HandoffError(f"{manifest} cannot be read: {error!r}") from error
    if not valid:
        raise HandoffError(f"{manifest} holds a name Docker does not take")
    if not saved.volumes:
        raise HandoffError(f"{source} holds no volumes")
    for key in sorted(saved.volumes):
        _check_tar(source / f"{key}{ARCHIVE_SUFFIX}")
    return saved


def _check_tar(archive: Path) -> None:
    """Raise unless the volume's tar holds every member whole and then only its end marker."""
    try:
        with tarfile.open(archive, "r:") as tar:
            members = tar.getmembers()
            # tarfile stops at a damaged header as if the tar ended there
            end = tar.offset
        with archive.open("rb") as file:
            file.seek(end)
            while chunk := file.read(CHUNK_BYTES):
                if chunk.strip(b"\0"):
                    raise tarfile.ReadError("a header is damaged")
        if not members or archive.stat().st_size - end < TAR_END_BYTES:
            raise tarfile.ReadError("it ends early")
    except (OSError, tarfile.TarError, ValueError) as error:
        raise HandoffError(f"{archive.name} cannot be restored: {error}") from error


def load_volumes(
    project: str, source: Path, image: str, dry_run: bool = False
) -> list[str]:
    """Replace every volume of the stopped `project` with the archives in `source`, under the names they were saved from; return the volume names. A dry run prints the commands instead."""
    saved = read_saved(source)
    volumes = {
        key: _compose_name(name, key, saved.project, project)
        for key, name in saved.volumes.items()
    }
    with nullcontext() if dry_run else _project_locked(project):
        _refuse_while_running(project, "load")
        current = list(_volumes(project).values())
        _refuse_unsafe_names(project, list(volumes.values()), current)
        _require_image(image, dry_run)
        whole = not _is_marked(project)
        # without the project's label, so only this module removes it, never `docker compose down --volumes`
        _change(["docker", "volume", "create", _mark(project)], dry_run)
        try:
            if whole and current:
                _remove_first(project, current.pop(0), dry_run)
            for name in current:
                _change(["docker", "volume", "rm", name], dry_run)
            for key, name in sorted(volumes.items()):
                _create(name, project, key, dry_run)
                command = _tar(image, f"{name}:/volume", "-xf", "-")
                archive = source / f"{key}{ARCHIVE_SUFFIX}"
                if dry_run:
                    _echo(command, f"< {shlex.quote(str(archive))}")
                    continue
                with archive.open("rb") as stdin:
                    _docker(command, stdin=stdin)
            _refuse_while_running(project, "finish the load")
            if not dry_run and _volumes(project) != volumes:
                raise HandoffError(
                    "another command changed the volumes during the load"
                )
            _change(["docker", "volume", "rm", _mark(project)], dry_run)
        except NothingRemovedError:
            raise
        except BaseException:
            console.error(_incomplete(project), markup=False)
            raise
    return sorted(volumes)


def _refuse_unsafe_names(project: str, wanted: list[str], current: list[str]) -> None:
    """Raise unless `project` can replace its `current` volumes with the `wanted` ones and touch no other."""
    twice = {name for name in wanted if wanted.count(name) > 1}
    if twice:
        raise HandoffError(f"two archives would fill volume {', '.join(sorted(twice))}")
    foreign = sorted((set(wanted) & _every_volume()) - set(current))
    if foreign:
        raise HandoffError(
            f"volume {', '.join(foreign)} exists and is not one of Compose project"
            f" {project}'s; no volume removed. See whose it is with"
            f" `docker volume inspect {foreign[0]}`; when nobody needs its data,"
            f" remove it with `docker volume rm {foreign[0]}`, then try again"
        )
    if held := _held(current):
        raise HandoffError(f"no volume removed: {held}")


def _held(volumes: list[str]) -> str:
    """The first of `volumes` that a container uses and how to free it, or "" when all are free."""
    for name in volumes:
        users = _docker(
            ["docker", "ps", "--all", "--filter", f"volume={name}"]
            + ["--format", "{{.Names}}"]
        ).split()
        if users:
            return (
                f"container {', '.join(users)} uses volume {name}; when you no longer"
                f" need it, remove it with `docker rm --force {' '.join(users)}`,"
                " then try again"
            )
    return ""


def _remove_first(project: str, name: str, dry_run: bool) -> None:
    """Remove the first volume of a load into whole volumes; when a container took it, nothing changed, so drop the mark."""
    try:
        _change(["docker", "volume", "rm", name], dry_run)
    except HandoffError as error:
        # any other failed removal may have deleted part of the volume's files
        if held := _held([name]):
            _docker(["docker", "volume", "rm", _mark(project)])
            raise NothingRemovedError(f"no volume removed: {held}") from error
        raise


@contextmanager
def deleting_volumes(project: str) -> Generator[None]:
    """Refuse every save and load of `project` while the block deletes its volumes; then raise if one is left, else drop the mark of an unfinished load."""
    with _project_locked(project):
        yield
        if left := list(_volumes(project).values()):
            raise HandoffError(
                _held(left)
                or f"volume {', '.join(left)} is still there; run `bake down --volumes` again"
            )
        if _is_marked(project):
            _docker(["docker", "volume", "rm", _mark(project)])


def _mark(project: str) -> str:
    """The volume that exists while the volumes of `project` may be incomplete."""
    return f"{project}_{UNFINISHED}"


def _is_marked(project: str) -> bool:
    return _mark(project) in _every_volume()


def _incomplete(project: str) -> str:
    return (
        f"the volumes of Compose project {project} are incomplete, because a load into"
        " them did not finish; run `bake state pull` or `bake handoff load` again, or"
        " `bake down --volumes` to start empty"
    )


@contextmanager
def _project_locked(project: str) -> Generator[None]:
    """Hold the one lock on the volumes of `project`, for every worktree of this user."""
    LOCKS.mkdir(parents=True, exist_ok=True)
    lock = LOCKS / f"{project}.lock"
    lock.touch()
    refusal = HandoffError(
        f"another command is saving, loading or deleting the volumes of Compose project {project};"
        " try again when it ends"
    )
    with exclusive(lock, refusal):
        yield


def _docker(
    command: list[str],
    stdin: IO[bytes] | None = None,
    stdout: IO[bytes] | int = subprocess.PIPE,
) -> str:
    """Run a `docker` command and return its output; raise HandoffError with its error message when it fails."""
    try:
        result = subprocess.run(
            command, stdin=stdin, stdout=stdout, stderr=subprocess.PIPE, check=False
        )
    except FileNotFoundError as error:
        raise HandoffError("`docker` is not installed") from error
    if result.returncode:
        raise HandoffError(f"{shlex.join(command)} failed\n{result.stderr.decode()}")
    return (result.stdout or b"").decode()


def _create(name: str, project: str, key: str, dry_run: bool) -> None:
    _change(
        ["docker", "volume", "create", name]
        + ["--label", f"{PROJECT_LABEL}={project}"]
        + ["--label", f"{VOLUME_LABEL}={key}"],
        dry_run,
    )


def _change(command: list[str], dry_run: bool) -> None:
    """Run a `command` that changes something; a dry run only prints it."""
    if dry_run:
        _echo(command)
        return
    _docker(command)


def _echo(command: list[str], redirect: str = "") -> None:
    console.cmd(f"{shlex.join(command)} {redirect}".rstrip(), soft_wrap=True)


def _compose_name(name: str, key: str, saved_project: str, project: str) -> str:
    """The name Compose gives `key` in `project`: its own when the Compose file sets `name:`, else `<project>_<key>`."""
    return f"{project}_{key}" if name == f"{saved_project}_{key}" else name


def _refuse_while_running(project: str, action: str) -> None:
    containers = _docker(
        ["docker", "ps", "--all", "--quiet"]
        + ["--filter", f"label={PROJECT_LABEL}={project}"]
    ).split()
    if containers:
        raise HandoffError(
            f"cannot {action} while Compose project {project} has containers;"
            " stop the core with `bake down` first"
        )


def _require_image(image: str, dry_run: bool) -> None:
    """Run `image` once, which pulls it when it is missing, so a load that cannot use it fails before it removes a volume."""
    try:
        _change(["docker", "run", "--rm", image, "true"], dry_run)
    except HandoffError as error:
        raise HandoffError(f"no volume removed: {error}") from error


def _every_volume() -> set[str]:
    return set(_docker(["docker", "volume", "ls", "--format", "{{.Name}}"]).split())


def _volumes(project: str) -> dict[str, str]:
    """Every volume of `project` but its mark, its name by its key in the Compose file."""
    lines = _docker(
        ["docker", "volume", "ls", "--filter", f"label={PROJECT_LABEL}={project}"]
        + ["--format", f'{{{{.Name}}}} {{{{.Label "{VOLUME_LABEL}"}}}}']
    ).splitlines()
    named = (line.split(" ", 1) for line in lines)
    return {key: name for name, key in named if name != _mark(project)}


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
