"""Snapshot files as assets of one GitHub release, through the `gh` command line."""

import hashlib
import json
import os
import re
import subprocess
import tempfile
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import chain
from pathlib import Path
from typing import Any

from bake import console

from scripts.bakefile.errors import StateError

TAG = "state"
LOCK = "bake-state.lock"
# GitHub takes only files under 2 GiB
MAX_BYTES = 2 * 1024**3
REPO_NAME = re.compile(r"[A-Za-z0-9-]+/(?!\.{1,2}\Z)[A-Za-z0-9._-]+")
NOT_FOR_GH = ("GH_DEBUG", "DEBUG", "CLICOLOR_FORCE", "GH_FORCE_TTY")
URL_QUERY = re.compile(r"(https?://[^\s?]+)\?[^\s)\"]+")


class _NotFoundError(StateError):
    """GitHub answered 404."""


@dataclass(frozen=True)
class _Asset:
    """One file of the release; `uploaded` is false while its upload runs and after one that broke off."""

    id: int
    name: str
    label: str
    size: int
    digest: str | None
    uploaded: bool
    created: str

    def holds(self, file: Path) -> bool:
        """Whether GitHub has all of `file`: its size, and its checksum when GitHub gives one."""
        if not self.uploaded or self.size != file.stat().st_size:
            return False
        with file.open("rb") as content:
            checksum = hashlib.file_digest(content, "sha256").hexdigest()
        return self.digest in (None, f"sha256:{checksum}")


class GitHubReleaseBackend:
    """Snapshot files in the release `state` of `repo` (`owner/name`), created when a command first locks it."""

    def __init__(self, repo: str) -> None:
        if not REPO_NAME.fullmatch(repo):
            raise StateError(
                "the github-release backend needs GITHUB_REPOSITORY as owner/name;"
                " its value is not shown, since it may hold a token"
            )
        self._repo = repo
        self._lock: _Asset | None = None

    @contextmanager
    def locked(self) -> Generator[None]:
        """Hold the lock, an asset of its own, since GitHub takes a name only once in a release."""
        lock = self._lock = self._take_lock()
        try:
            yield
        except BaseException:
            try:
                self._free(lock)
            except StateError as error:
                console.error(str(error), markup=False)
            raise
        else:
            self._free(lock)
        finally:
            self._lock = None

    def names(self) -> list[str]:
        return list(self._assets_while_locked())

    def save(self, archive: Path) -> None:
        if archive.stat().st_size >= MAX_BYTES:
            raise StateError(
                f"{archive.name} is 2 GiB or more, which GitHub refuses; nothing saved"
            )
        if archive.name in self._assets_while_locked():
            raise StateError(f"{archive.name} is already there; nothing saved")
        self._upload(archive)

    def load(self, name: str, to: Path) -> Path:
        asset = self._asset(name, self._assets_while_locked())
        if not asset.uploaded:
            raise StateError(
                f"the upload of {name} broke off, or still runs on another computer;"
                " if none runs, `bake state rollback --yes` deletes it"
            )
        self._release("download", "--pattern", name, "--dir", str(to))
        copy = to / name
        if not copy.is_file() or not asset.holds(copy):
            raise StateError(f"{name} was not downloaded whole; try again")
        return copy

    def file(self, name: str) -> None:
        """None: reading `name` needs a download."""

    def delete(self, name: str) -> None:
        asset = self._asset(name, self._assets_while_locked())
        unclear = (
            f"the delete of {name} may still finish;"
            " run `bake state list` before you retry"
        )
        try:
            self._delete(asset)
        except StateError as error:
            raise StateError(f"{error}\n{unclear}") from error
        except BaseException:
            console.error(unclear, markup=False)
            raise

    def _take_lock(self) -> _Asset:
        try:
            self._read_release()
        except _NotFoundError:
            self._create_release()
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / LOCK
            file.write_text("One `bake state` command holds this release.\n")
            try:
                return self._upload(file)
            except StateError as error:
                holder = self._assets().get(LOCK)
                if holder is None:
                    raise
                raise StateError(
                    f"another `bake state` command holds the release {TAG} of {self._repo}"
                    f" since {holder.created}; try again when it ends. If it was killed,"
                    f" {self._how_to_free(holder)}"
                ) from error

    def _free(self, lock: _Asset) -> None:
        """Delete this command's own `lock`; raise when it stays or was gone before."""
        try:
            was_there = self._delete(lock)
        except StateError as error:
            raise StateError(f"{error}\n{self._lock_state(lock)}") from error
        except BaseException:
            console.error(self._lock_state(lock), markup=False)
            raise
        if not was_there:
            raise StateError(
                "the lock was gone before this command ended, so another one may have"
                " run at the same time; check `bake state list`"
            )

    def _lock_state(self, lock: _Asset) -> str:
        """What became of `lock`, with the command that frees it only while it is there."""
        try:
            there = self._holds(lock)
        except StateError:
            return "the lock may still be there; the next `bake state` command says how to free it"
        if not there:
            return "the lock is freed"
        return f"the lock is still there; {self._how_to_free(lock)}"

    def _how_to_free(self, lock: _Asset) -> str:
        return (
            "check that no job still runs, then free it with"
            f" `gh api --method DELETE {self._path(lock)}`"
        )

    def _create_release(self) -> None:
        self._refuse_unless_missing()
        notes = "State snapshots. `bake state` adds and deletes the files."
        self._release(
            *("create", "--title", TAG, "--notes", notes),
            *("--prerelease", "--latest=false"),
        )

    def _refuse_unless_missing(self) -> None:
        """Raise unless the list of releases proves there is none, since GitHub also answers 404 for a draft and for a repo it hides."""
        path = f"repos/{self._repo}/releases?per_page=100"
        pages = json.loads(self._gh("api", "--paginate", "--slurp", path))
        for release in chain.from_iterable(pages):
            if release["draft"] and TAG in (release["tag_name"], release["name"]):
                raise StateError(
                    f"the release {TAG} of {self._repo} is a draft; publish it or delete it first"
                )
            if not release["draft"] and release["tag_name"] == TAG:
                raise StateError(
                    f"GitHub lists the release {TAG} of {self._repo} but did not find it; try again"
                )

    def _upload(self, file: Path) -> _Asset:
        """Upload `file` and prove GitHub has all of it; a failure removes what this upload left, and nothing else."""
        label = f"{file.name} (upload {uuid.uuid4().hex})"
        try:
            self._release("upload", f"{file.name}#{label}", cwd=file.parent)
            asset = self._asset(file.name, self._assets())
            if asset.label != label or not asset.holds(file):
                raise StateError(f"{file.name} was not uploaded whole; nothing saved")
        except BaseException:
            self._remove_leftover(file.name, label)
            raise
        return asset

    def _remove_leftover(self, name: str, label: str) -> None:
        """Delete the asset `name` only if the upload with `label` made it; say what stays."""
        try:
            found = [asset for asset in self._read_release() if asset.name == name]
            for asset in found:
                if asset.label == label:
                    self._delete(asset)
        except StateError as error:
            console.error(
                f"{error}\n{name} may still be in the release {TAG} of {self._repo}",
                markup=False,
            )
            return
        if any(asset.label != label for asset in found):
            console.error(
                f"{name} in the release {TAG} is of another upload and stays",
                markup=False,
            )

    def _delete(self, asset: _Asset) -> bool:
        """Delete by id, so a file that took the same name since is safe; return whether this call did it, and raise unless the asset is proven gone."""
        try:
            self._gh("api", "--method", "DELETE", self._path(asset))
        except StateError as error:
            try:
                there = self._holds(asset)
            except StateError as unread:
                raise StateError(
                    f"{error}\n{unread}\n{asset.name} may be gone"
                ) from error
            if there:
                raise
            return not isinstance(error, _NotFoundError)
        return True

    def _holds(self, asset: _Asset) -> bool:
        """Whether the release has the asset with this id; raise when the release cannot be read, a 404 included."""
        return any(found.id == asset.id for found in self._read_release())

    def _path(self, asset: _Asset) -> str:
        return f"repos/{self._repo}/releases/assets/{asset.id}"

    def _asset(self, name: str, assets: dict[str, _Asset]) -> _Asset:
        if name not in assets:
            raise StateError(f"{name} is not in the release {TAG} of {self._repo}")
        return assets[name]

    def _assets_while_locked(self) -> dict[str, _Asset]:
        """The assets; raise when this command's lock was taken away, since another command may then be at work."""
        assets = self._assets()
        held = assets.get(LOCK)
        if self._lock and (held is None or held.id != self._lock.id):
            raise StateError(
                f"the lock of this command on the release {TAG} is gone; it stops here"
            )
        return assets

    def _assets(self) -> dict[str, _Asset]:
        """Every asset by name; none when the repo has no release."""
        try:
            found = self._read_release()
        except _NotFoundError:
            self._refuse_unless_missing()
            return {}
        assets: dict[str, _Asset] = {}
        for asset in found:
            if asset.name in assets:
                raise StateError(
                    f"the release {TAG} of {self._repo} holds twice the file {asset.name};"
                    " delete the wrong one by hand"
                )
            assets[asset.name] = asset
        return assets

    def _read_release(self) -> list[_Asset]:
        # `gh release view` says "release not found" for some network errors too
        answer = self._gh("api", f"repos/{self._repo}/releases/tags/{TAG}")
        return [_asset_of(found) for found in json.loads(answer)["assets"]]

    def _release(self, action: str, *args: str, cwd: Path | None = None) -> None:
        self._gh("release", action, TAG, *args, "--repo", self._repo, cwd=cwd)

    def _gh(self, *args: str, cwd: Path | None = None) -> str:
        """Run `gh` and return its output; raise StateError with its message, without the signed part of a URL."""
        env = {k: v for k, v in os.environ.items() if k not in NOT_FOR_GH}
        try:
            result = subprocess.run(
                ["gh", *args],
                cwd=cwd,
                env=env | {"GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=False,
            )
        except FileNotFoundError as error:
            raise StateError("`gh` is not installed") from error
        if result.returncode:
            message = URL_QUERY.sub(r"\1", result.stderr.strip())
            kind = _NotFoundError if "(HTTP 404)" in message else StateError
            raise kind(f"gh {' '.join(args[:3])} failed\n{message}")
        return result.stdout


def _asset_of(found: dict[str, Any]) -> _Asset:
    return _Asset(
        id=found["id"],
        name=found["name"],
        label=found["label"] or "",
        size=found["size"],
        digest=found.get("digest"),
        uploaded=found["state"] == "uploaded",
        created=found["created_at"],
    )
