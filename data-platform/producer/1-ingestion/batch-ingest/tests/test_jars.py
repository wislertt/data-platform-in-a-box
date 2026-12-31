import hashlib
import os
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from helpers import LEAF, bake

from batch_ingest.jars import Jar, JarError, fetch_jars, load_jars
from batch_ingest.spark import PIN_FILE

BODY = b"the bytes of a jar" * 1000
JAR = Jar("org.example:thing:1.0", hashlib.sha256(BODY).hexdigest())


@dataclass
class Repository:
    """A Maven repository on this computer that can break off half way through an answer."""

    url: str = ""
    breaks_off: bool = False
    requests: int = 0


@pytest.fixture
def repository() -> Iterator[Repository]:
    served = Repository()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            served.requests += 1
            if self.path != "/org/example/thing/1.0/thing-1.0.jar":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(BODY)))
            self.end_headers()
            self.wfile.write(BODY[: len(BODY) // 2] if served.breaks_off else BODY)

        def log_message(self, format: str, *args: object) -> None: ...

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    served.url = f"http://127.0.0.1:{server.server_port}"
    try:
        yield served
    finally:
        server.shutdown()
        server.server_close()


def test_a_jar_is_downloaded_once(tmp_path: Path, repository: Repository) -> None:
    [first] = fetch_jars([JAR], tmp_path, repository.url)
    [again] = fetch_jars([JAR], tmp_path, repository.url)

    assert first == again == tmp_path / "thing-1.0.jar"
    assert first.read_bytes() == BODY
    # Spark's user in the container is not the file's owner
    assert first.stat().st_mode & 0o444 == 0o444
    assert repository.requests == 1


def test_a_download_that_breaks_off_leaves_no_file(
    tmp_path: Path, repository: Repository
) -> None:
    repository.breaks_off = True
    with pytest.raises(JarError):
        fetch_jars([JAR], tmp_path, repository.url)
    assert list(tmp_path.iterdir()) == []

    repository.breaks_off = False
    [jar] = fetch_jars([JAR], tmp_path, repository.url)
    assert jar.read_bytes() == BODY


def test_a_cached_jar_with_another_hash_is_refused_and_kept(
    tmp_path: Path, repository: Repository
) -> None:
    (tmp_path / "thing-1.0.jar").write_bytes(b"tampered")

    with pytest.raises(JarError, match="SHA-256"):
        fetch_jars([JAR], tmp_path, repository.url)

    assert (tmp_path / "thing-1.0.jar").read_bytes() == b"tampered"
    assert repository.requests == 0


def test_a_jar_with_a_wrong_hash_stops_the_job_before_any_docker_command(
    tmp_path: Path,
) -> None:
    jars = tmp_path / "jars"
    jars.mkdir()
    (jars / load_jars(PIN_FILE)[0].file_name).write_bytes(b"not the jar")
    # a `docker` that only records that it was called
    called = tmp_path / "docker-was-called"
    shim = tmp_path / "bin" / "docker"
    shim.parent.mkdir()
    shim.write_text(f"#!/bin/sh\ntouch '{called}'\nexit 1\n")
    shim.chmod(0o755)

    result = bake(
        "land-oltp",
        "--logical-date",
        "2026-01-01",
        "--loaded-at",
        "2026-12-30T08:00:00+00:00",
        cwd=LEAF,
        env={
            "SPARK_JARS_DIR": str(jars),
            "PATH": f"{shim.parent}{os.pathsep}{os.environ['PATH']}",
        },
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "SHA-256" in result.stdout + result.stderr
    assert not called.exists()
