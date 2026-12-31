"""Numbered snapshots of a Compose project's saved volumes, the newest few kept on a backend."""

import filecmp
import gzip
import json
import os
import re
import shutil
import tarfile
import tempfile
import zlib
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from scripts.bakefile.errors import StateError
from scripts.bakefile.handoff import (
    CHUNK_BYTES,
    MANIFEST,
    HandoffError,
    Saved,
    exclusive,
    read_saved,
)
from scripts.bakefile.state_github import GitHubReleaseBackend

BackendName = Literal["local", "github-release"]
KEEP = 3
LABEL = re.compile(r"[A-Za-z0-9._-]+")
LAST_NUMBER = 999_999
PART = ".state-push.part"
UNREADABLE = (EOFError, gzip.BadGzipFile, tarfile.TarError, zlib.error)


@dataclass(frozen=True, order=True)
class Snapshot:
    """One saved state; a higher number is newer, and `name` is its file name."""

    number: int
    name: str


@dataclass(frozen=True)
class Pushed:
    """What a push saved, and the older snapshots it then deleted."""

    saved: Snapshot
    deleted: list[Snapshot]


class StateBackend(Protocol):
    """Where snapshot files live, by file name."""

    def locked(self) -> AbstractContextManager[None]:
        """Hold every snapshot there for one command; raise StateError when another command holds them."""
        ...

    def names(self) -> list[str]:
        """Every file name there, other environments' snapshots and foreign files included."""
        ...

    def save(self, archive: Path) -> None:
        """Store `archive` under its own name, or raise and leave nothing under that name."""
        ...

    def load(self, name: str, to: Path) -> Path:
        """Copy the file `name` into the folder `to` and return the copy."""
        ...

    def file(self, name: str) -> Path | None:
        """The file `name` itself, or None when reading it needs a download."""
        ...

    def delete(self, name: str) -> None:
        """Delete the one file `name`."""
        ...


@dataclass(frozen=True)
class LocalBackend:
    """Snapshot files in a folder on this computer."""

    folder: Path

    @contextmanager
    def locked(self) -> Generator[None]:
        self._make_folder()
        refusal = StateError(
            f"another `bake state` command is using {self.folder}; try again when it ends"
        )
        with exclusive(self.folder, refusal):
            (self.folder / PART).unlink(missing_ok=True)
            yield

    def names(self) -> list[str]:
        if not self.folder.exists():
            return []
        if not self.folder.is_dir():
            raise StateError(f"STATE_DIR {self.folder} is not a folder")
        return [path.name for path in self.folder.iterdir() if path.is_file()]

    def save(self, archive: Path) -> None:
        self._make_folder()
        target = self.folder / archive.name
        if target.exists():
            raise StateError(f"{archive.name} is already there; nothing saved")
        part = self.folder / PART
        part.touch(mode=0o600)
        try:
            shutil.copyfile(archive, part)
            if not filecmp.cmp(archive, part, shallow=False):
                raise StateError(f"{archive.name} was not copied whole; nothing saved")
            part.rename(target)
        finally:
            part.unlink(missing_ok=True)

    def load(self, name: str, to: Path) -> Path:
        return Path(shutil.copyfile(self.folder / name, to / name))

    def file(self, name: str) -> Path:
        return self.folder / name

    def delete(self, name: str) -> None:
        (self.folder / name).unlink()

    def _make_folder(self) -> None:
        self.names()
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)


def state_backend(name: BackendName, folder: Path) -> StateBackend:
    """The backend `name`; `local` keeps its files in `folder`, `github-release` in the repo GITHUB_REPOSITORY names."""
    if name == "local":
        return LocalBackend(folder)
    if os.environ.get("ENV") == "":
        raise StateError(
            "ENV is empty; the github-release backend needs it set, or unset for d"
        )
    return GitHubReleaseBackend(os.environ.get("GITHUB_REPOSITORY", ""))


class StateStore:
    """The snapshots of one environment on a backend; `on_deleted` is called after each delete."""

    def __init__(
        self,
        backend: StateBackend,
        env: str,
        on_deleted: Callable[[Snapshot], None] = lambda _: None,
    ) -> None:
        self._backend = backend
        self._on_deleted = on_deleted
        self._env = env
        self._pattern = re.compile(
            rf"state-{re.escape(env)}-([0-9]{{6}})-{LABEL.pattern}\.tar\.gz"
        )

    def locked(self) -> AbstractContextManager[None]:
        """Hold the snapshots while one command changes or restores them."""
        return self._backend.locked()

    def snapshots(self) -> list[Snapshot]:
        """Every snapshot of this environment, newest first; any other file is left out."""
        found = [self._pattern.fullmatch(name) for name in self._backend.names()]
        return sorted((Snapshot(int(m[1]), m[0]) for m in found if m), reverse=True)

    def next_snapshot(self, label: str, project: str | None) -> Snapshot:
        """The snapshot a push with `label` would save; refuse when the newest one is damaged or is not of `project`, where None allows any."""
        if not LABEL.fullmatch(label):
            raise StateError(
                f"label {label!r} may hold only letters, digits, . _ and -"
            )
        if ".." in label or label.endswith("."):
            raise StateError(
                f"label {label!r} may not hold two dots in a row or end in a dot, since GitHub renames such a file"
            )
        with tempfile.TemporaryDirectory() as tmp:
            newest = self.pull(Path(tmp), project)
        number = newest.number + 1 if newest else 1
        if number > LAST_NUMBER:
            raise StateError(f"no number is left after {LAST_NUMBER}")
        return Snapshot(number, f"state-{self._env}-{number:06d}-{label}.tar.gz")

    def push(
        self,
        volumes: Path,
        snapshot: Snapshot,
        on_saved: Callable[[Snapshot], None] = lambda _: None,
    ) -> Pushed:
        """Save the folder `save_volumes` wrote as `snapshot`, which `next_snapshot` gave, call `on_saved`, then delete all but the newest KEEP."""
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / snapshot.name
            with tarfile.open(archive, "w:gz") as tar:
                # the manifest goes first, so `project_of` need not read the volumes
                for file in sorted(volumes.iterdir(), key=lambda f: f.name != MANIFEST):
                    tar.add(file, file.name)
            _unpack(archive, Path(tmp) / "unpacked")
            self._backend.save(archive)
        on_saved(snapshot)
        return Pushed(snapshot, self._delete(self.snapshots()[KEEP:]))

    def pull(self, to: Path, project: str | None) -> Snapshot | None:
        """Unpack the newest snapshot into `to`, checked and ready for `load_volumes`; None when there is none. Refuse one that is not of `project`, where None allows any."""
        snapshot = next(iter(self.snapshots()), None)
        if snapshot is None:
            return None
        with tempfile.TemporaryDirectory() as tmp:
            archive = self._backend.load(snapshot.name, Path(tmp))
            try:
                saved = _unpack(archive, to)
            except StateError as error:
                raise StateError(
                    f"{error}\n`bake state rollback --yes` deletes it"
                ) from error
        if project not in (None, saved.project):
            raise StateError(
                f"{snapshot.name} was saved from Compose project {saved.project}, not"
                f" {project}; pass --any-project to go on. Later pushes then delete the"
                f" snapshots of {saved.project}; with STATE_BACKEND=local, a STATE_DIR of"
                " its own per project keeps both"
            )
        return snapshot

    def project_of(self, snapshot: Snapshot) -> str | None:
        """The Compose project `snapshot` was saved from; None when that needs a download or cannot be read."""
        file = self._backend.file(snapshot.name)
        if file is None:
            return None
        try:
            with tarfile.open(file, "r:gz") as tar:
                first = tar.next()
                if first is None or first.name != MANIFEST:
                    return None
                manifest = tar.extractfile(first)
                return str(json.load(manifest)["project"]) if manifest else None
        except (*UNREADABLE, OSError, KeyError, TypeError, ValueError):
            return None

    def rollback(self, shown: list[Snapshot] | None = None) -> list[Snapshot]:
        """Delete the newest snapshot, and only if it is the one in `shown` when that is given; return what was deleted."""
        return self._delete_shown(self.snapshots()[:1], shown)

    def reset(self, shown: list[Snapshot] | None = None) -> list[Snapshot]:
        """Delete every snapshot of this environment, and only if they are those in `shown` when that is given; return them."""
        return self._delete_shown(self.snapshots(), shown)

    def _delete_shown(
        self, doomed: list[Snapshot], shown: list[Snapshot] | None
    ) -> list[Snapshot]:
        if shown not in (None, doomed):
            raise StateError(
                "another command changed the snapshots just before this one; nothing"
                " deleted. Look at `bake state list` and try again"
            )
        return self._delete(doomed)

    def _delete(self, snapshots: list[Snapshot]) -> list[Snapshot]:
        """Delete `snapshots`, oldest first, so a delete that fails part way leaves the newest."""
        for snapshot in reversed(snapshots):
            self._backend.delete(snapshot.name)
            self._on_deleted(snapshot)
        return snapshots


def _unpack(archive: Path, to: Path) -> Saved:
    """Unpack `archive` into `to`; raise StateError unless `load_volumes` can restore every volume from it."""
    try:
        _read_to_checksum(archive)
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(to, filter="data")
        return read_saved(to)
    except (*UNREADABLE, HandoffError) as error:
        raise StateError(f"{archive.name} is not a usable snapshot: {error}") from error


def _read_to_checksum(archive: Path) -> None:
    """Read `archive` to its end, where gzip compares the checksum; tarfile stops before it."""
    with gzip.open(archive) as stream:
        while stream.read(CHUNK_BYTES):
            pass
