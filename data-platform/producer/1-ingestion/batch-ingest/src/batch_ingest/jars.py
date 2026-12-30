import hashlib
import os
import tempfile
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path

import yaml

MAVEN_CENTRAL = "https://repo1.maven.org/maven2"


class JarError(Exception):
    """A jar could not be had with its pinned hash."""


@dataclass(frozen=True)
class Jar:
    """One jar, pinned by its Maven coordinates `group:artifact:version` and its SHA-256."""

    coordinates: str
    sha256: str

    @property
    def file_name(self) -> str:
        _, artifact, version = self.coordinates.split(":")
        return f"{artifact}-{version}.jar"

    @property
    def path(self) -> str:
        """Where a Maven repository keeps the jar."""
        group, artifact, version = self.coordinates.split(":")
        return f"{group.replace('.', '/')}/{artifact}/{version}/{self.file_name}"


def load_jars(pin_file: Path) -> list[Jar]:
    return [Jar(**jar) for jar in yaml.safe_load(pin_file.read_text())["jars"]]


def _check(jar: Jar, file: Path, found: str) -> None:
    with file.open("rb") as content:
        digest = hashlib.file_digest(content, "sha256").hexdigest()
    if digest != jar.sha256:
        raise JarError(f"{found} has SHA-256 {digest}, the pin says {jar.sha256}")


def _download(jar: Jar, target: Path, repository: str) -> None:
    """Fetch beside `target` and rename only a checked file, so a broken download is never taken for the jar."""
    url = f"{repository}/{jar.path}"
    handle, name = tempfile.mkstemp(dir=target.parent, suffix=".partial")
    partial = Path(name)
    try:
        with os.fdopen(handle, "wb") as out:
            request = urllib.request.Request(
                url, headers={"User-Agent": "batch-ingest"}
            )
            with urllib.request.urlopen(request, timeout=60) as response:
                while chunk := response.read(1 << 20):
                    out.write(chunk)
        _check(jar, partial, f"the download of {url}")
        # Spark's user in the container is not the file's owner, and mkstemp gives the owner alone
        partial.chmod(0o644)
        partial.replace(target)
    except (OSError, HTTPException) as error:
        raise JarError(f"could not download {url}: {error}") from error
    finally:
        partial.unlink(missing_ok=True)


def fetch_jars(
    jars: Sequence[Jar], folder: Path, repository: str = MAVEN_CENTRAL
) -> list[Path]:
    """Every jar in `folder` with its pinned hash, downloading the ones not there yet."""
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for jar in jars:
        target = folder / jar.file_name
        if target.exists():
            _check(jar, target, f"{target} (delete it to download it again)")
        else:
            _download(jar, target, repository)
        files.append(target)
    return files
