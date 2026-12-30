"""A `gh` that knows one repo and its one release `state`, kept in a folder; run as a script it is that `gh`."""

import hashlib
import json
import os
import re
import signal
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    import pytest

REPO_NAME = "fake-owner/fake-repo"
TOKEN = "fake-token-never-to-be-shown"
SIGNED_URL = "https://files.invalid/a?X-Amz-Signature=never-to-be-shown"


class FakeGh:
    """A `gh` first on PATH, its assets and faults set by the test."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir()
        (folder / "gh").write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{__file__}" "{folder}" "$@"\n'
        )
        (folder / "gh").chmod(0o755)

    def use_in(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Put this `gh` first on PATH, and leave a real one without a login or a reachable host."""
        monkeypatch.setenv("PATH", f"{self.folder}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("GH_HOST", "github.invalid")
        monkeypatch.setenv("GH_CONFIG_DIR", str(self.folder / "no-login"))
        for name in ("GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("GH_TOKEN", TOKEN)
        monkeypatch.setenv("GITHUB_REPOSITORY", REPO_NAME)

    @property
    def release(self) -> Path:
        return self.folder / "release"

    def names(self) -> list[str]:
        """The name of every asset, oldest name first."""
        if not self.release.exists():
            return []
        return sorted(asset["name"] for asset in assets_in(self.release))

    def content(self, name: str) -> bytes:
        return (self.release / name / "content").read_bytes()

    def put(self, name: str, content: bytes, state: str = "uploaded") -> None:
        """Have the release hold the asset `name`, as somebody else uploaded it."""
        self.release.mkdir(exist_ok=True)
        fill_asset(add_asset(self.release, name, ""), content, state)

    def put_twice(self, name: str, content: bytes) -> None:
        """Have the release hold a second asset called `name`."""
        self.put(f"second-{name}", content)
        folder = self.release / f"second-{name}"
        write_asset(
            folder, json.loads((folder / "asset.json").read_text()) | {"name": name}
        )

    def make_draft(self) -> None:
        """Turn the release into a draft, which GitHub shows only in the list of releases."""
        self.release.mkdir(exist_ok=True)
        (self.folder / "draft").touch()

    def take_away(self, name: str) -> None:
        remove_asset(self.release / name)

    def calls(self) -> list[str]:
        """Each command line it was given, oldest first."""
        log = self.folder / "calls"
        return log.read_text().splitlines() if log.exists() else []

    def fail_on(self, words: str, how: str = "fail", only: int = 0) -> None:
        """Break each command that holds `words`, or only the one with that number from now, until `work_again`; `how` is a key of FAULTS."""
        assert how in FAULTS
        before = sum(words in call for call in self.calls())
        fault = [how, words, before + only if only else 0]
        (self.folder / "fault").write_text(json.dumps(fault))

    def work_again(self) -> None:
        (self.folder / "fault").unlink()


FAULTS = {
    "fail": "answers with a server error and does nothing",
    "not-found": "answers 404",
    "no-digest": "stores an upload without a checksum",
    "short": "stores half the file without a checksum, or downloads half, and says it went well",
    "changed": "stores as many bytes, but other ones, and says it went well",
    "broken-off": "leaves an unfinished asset and fails",
    "no-answer": "does its work and then fails",
    "taken": "finds that somebody else took the name just before",
    "overtaken": "runs just after another computer's push ended",
    "interrupt": "does nothing, because the user presses Ctrl-C",
}


def fail(message: str) -> NoReturn:
    sys.exit(f"fake gh: {message}")


def server_error() -> NoReturn:
    if os.environ.get("GH_DEBUG"):
        print(f"Authorization: token {os.environ['GH_TOKEN']}", file=sys.stderr)
    fail(f"HTTP 502: Bad Gateway ({SIGNED_URL})")


def not_found() -> NoReturn:
    print('{"message": "Not Found", "status": "404"}')
    fail("Not Found (HTTP 404)")


def assets_in(release: Path) -> list[dict[str, Any]]:
    return [json.loads(path.read_text()) for path in release.glob("*/asset.json")]


def print_json(answer: object) -> None:
    """Print as the real `gh api` does: with colours when the environment forces them."""
    forced = os.environ.keys() & {"CLICOLOR_FORCE", "GH_FORCE_TTY"}
    text = json.dumps(answer)
    print(f"\033[1;37m{text}\033[m" if forced else text)


def write_asset(folder: Path, asset: dict[str, Any]) -> None:
    part = folder / "part"
    part.write_text(json.dumps(asset))
    part.replace(folder / "asset.json")


def add_asset(release: Path, name: str, label: str) -> Path:
    """Take the free `name` for an upload that starts now; two at once cannot both have it."""
    folder = release / name
    try:
        folder.mkdir()
    except FileExistsError:
        fail(f"HTTP 422: Validation Failed\nalready_exists: {name}")
    created = "2026-01-01T00:00:00Z"
    write_asset(
        folder,
        {"id": time.time_ns(), "name": name, "label": label, "created_at": created}
        | {"size": 0, "digest": None, "state": "starter"},
    )
    return folder


def fill_asset(
    folder: Path, content: bytes, state: str = "uploaded", digest: bool = True
) -> None:
    (folder / "content").write_bytes(content)
    checksum = f"sha256:{hashlib.sha256(content).hexdigest()}" if digest else None
    asset = json.loads((folder / "asset.json").read_text())
    write_asset(
        folder, asset | {"size": len(content), "digest": checksum, "state": state}
    )


def remove_asset(folder: Path) -> None:
    for path in folder.iterdir():
        path.unlink()
    folder.rmdir()


def upload(release: Path, what: str, fault: str) -> None:
    path, _, label = what.partition("#")
    content = Path(path).read_bytes()
    # GitHub drops repeated dots from an asset's name
    name = re.sub(r"\.{2,}", ".", Path(path).name)
    if fault == "taken":
        fill_asset(add_asset(release, name, "theirs"), b"theirs")
    folder = add_asset(release, name, label)
    if fault == "broken-off":
        server_error()
    if fault == "short":
        content = content[: len(content) // 2]
    if fault == "changed":
        content = bytes(len(content))
    fill_asset(folder, content, digest=fault not in ("no-digest", "short"))


def download(release: Path, name: str, to: Path, fault: str) -> None:
    if not (release / name).exists():
        fail("no assets match the file pattern")
    if (to / name).exists():
        fail(f"{to / name} already exists")
    content = (release / name / "content").read_bytes()
    (to / name).write_bytes(
        content[: len(content) // 2] if fault == "short" else content
    )


def delete(release: Path, asset_id: str) -> None:
    for path in release.glob("*/asset.json"):
        if str(json.loads(path.read_text())["id"]) == asset_id:
            remove_asset(path.parent)
            return
    not_found()


def run(release: Path, args: list[str], fault: str) -> None:
    repo = f"repos/{REPO_NAME}"
    draft = (release.parent / "draft").exists()
    match args:
        case ["release", _, tag, *_] if tag != "state":
            fail(f"only the release `state` may be used, not {tag}")
        case ["release", *_, "--repo", other] if other != REPO_NAME:
            fail("release not found")
        case ["api", "--paginate", "--slurp", path] if path.startswith(
            f"{repo}/releases?"
        ):
            other = {"tag_name": "v1.0.0", "name": "state", "draft": False}
            ours = {"tag_name": "state", "name": "state", "draft": draft}
            print_json([[other], [ours] if release.exists() else []])
        case ["api", path] if path == f"{repo}/releases/tags/state":
            if draft or not release.exists():
                not_found()
            print_json({"tag_name": "state", "assets": assets_in(release)})
        case ["api", path] if not path.startswith(repo):
            not_found()
        case ["api", "--method", "DELETE", path] if path.startswith(
            f"{repo}/releases/assets/"
        ):
            delete(release, path.rsplit("/", 1)[1])
        case ["release", "create", _, "--title", _, "--notes", _, *flags]:
            if flags[:2] != ["--prerelease", "--latest=false"]:
                fail("the release would be shown as the latest one")
            if release.exists():
                fail("HTTP 422: Validation Failed\ntag_name already exists")
            release.mkdir()
        case ["release", "upload", _, what, "--repo", _]:
            upload(release, what, fault)
        case ["release", "download", _, "--pattern", name, "--dir", to, "--repo", _]:
            download(release, name, Path(to), fault)
        case _:
            fail(f"unknown command: {' '.join(args)}")


def main(folder: Path, args: list[str]) -> None:
    line = " ".join(args)
    with (folder / "calls").open("a") as log:
        log.write(line.replace("\n", " ") + "\n")
    fault = ""
    if (folder / "fault").exists():
        how, words, only = json.loads((folder / "fault").read_text())
        number = sum(
            words in call for call in (folder / "calls").read_text().splitlines()
        )
        fault = how if words in line and only in (0, number) else ""
    if fault == "fail":
        server_error()
    if fault == "not-found":
        not_found()
    if fault == "interrupt":
        os.kill(os.getppid(), signal.SIGINT)
        return
    if fault == "overtaken":
        name = "state-d-000004-theirs.tar.gz"
        fill_asset(add_asset(folder / "release", name, "theirs"), b"theirs")
    run(folder / "release", args, fault)
    if fault == "no-answer":
        server_error()


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2:])
