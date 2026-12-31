import os
from pathlib import Path

import pytest
from helpers import LEAF, bake

from batch_ingest.spark import SparkCompose


def test_run_mounts_the_callers_folders_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said = tmp_path / "arguments"
    docker = tmp_path / "docker"
    docker.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {said}\n')
    docker.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")

    code = SparkCompose("some-project", tmp_path).run(
        [], "job.py", "--flag", mounts=[(tmp_path, "/data")]
    )

    assert code == 0
    arguments = said.read_text().splitlines()
    at = arguments.index("--volume")
    assert arguments[at + 1] == f"{tmp_path.resolve()}:/data:ro"
    # an option of `run`, so it comes before the service
    assert at < arguments.index("spark")
    assert arguments[-2:] == ["/work/job.py", "--flag"]


def test_land_oltp_with_the_core_down_starts_nothing(tmp_path: Path) -> None:
    said = tmp_path / "arguments"
    docker = tmp_path / "docker"
    # a `docker` with no service running, which only records what it was asked
    docker.write_text(f'#!/bin/sh\necho "$@" >> {said}\n')
    docker.chmod(0o755)

    result = bake(
        "land-oltp",
        "--logical-date",
        "2026-01-01",
        "--loaded-at",
        "2026-12-30T08:00:00+00:00",
        cwd=LEAF,
        env={"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "bake up" in result.stdout + result.stderr
    [asked] = said.read_text().splitlines()
    assert " ps " in asked
