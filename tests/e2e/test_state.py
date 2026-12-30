"""`bake state` on the volumes of a real object store, the only component started; needs Docker."""

import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from object_store import DEFAULT_OBJECT_STORE, StoreCompose, get_store
from object_store.buckets import s3_client

from scripts.bakefile.handoff import PROJECT_LABEL, UNFINISHED, VOLUME_LABEL
from scripts.bakefile.locations import OBJECT_STORE_LEAF, REPO
from tests.helpers import run_bake

SNAPSHOT = "state-d-000001-2026-01-01.tar.gz"
BUCKET = "raw-state-test"


class Platform:
    """A `d` object store in a Compose project and state folder of its own."""

    def __init__(self, folder: Path) -> None:
        self.project = f"dpbox-test-{uuid.uuid4().hex[:6]}"
        self.state = folder / "state"
        self.env = {
            "ENV": "d",
            "COMPOSE_PROJECT_NAME": self.project,
            "LOCAL_AWS_CONFIG": str(folder / "aws-config"),
            "STATE_BACKEND": "local",
            "STATE_DIR": str(self.state),
        }

    def result(self, *args: str) -> tuple[int, str]:
        return run_bake(*args, env=self.env)

    def bake(self, *args: str) -> str:
        code, output = self.result(*args)
        assert code == 0, f"bake {' '.join(args)} failed:\n{output}"
        return output

    def up(self) -> None:
        self.bake("-C", str(OBJECT_STORE_LEAF), "up")

    def _s3(self) -> Any:
        store = get_store(DEFAULT_OBJECT_STORE)
        return s3_client(store, StoreCompose(self.project, store).s3_address())

    def write(self, content: str) -> None:
        s3 = self._s3()
        if BUCKET not in [found["Name"] for found in s3.list_buckets()["Buckets"]]:
            s3.create_bucket(Bucket=BUCKET)
        s3.put_object(Bucket=BUCKET, Key="day", Body=content.encode())

    def read(self) -> str:
        return self._s3().get_object(Bucket=BUCKET, Key="day")["Body"].read().decode()


@pytest.fixture(scope="module", autouse=True)
def leaf_environment() -> None:
    subprocess.run(
        ["uv", "sync", "--frozen", "--all-groups", "--all-extras"]
        + ["--project", str(REPO / OBJECT_STORE_LEAF)],
        check=True,
    )


@pytest.fixture
def platform() -> Generator[Platform]:
    """A platform whose store held "pushed" at its one push and holds "newer" now, running."""
    folder = Path(tempfile.mkdtemp(prefix="dpbox-test-"))
    platform = Platform(folder)
    try:
        platform.up()
        platform.write("pushed")
        platform.bake("state", "push", "--label", "2026-01-01")
        platform.up()
        platform.write("newer")
        yield platform
    finally:
        platform.bake("down", "--volumes")
        shutil.rmtree(folder, ignore_errors=True)


def test_a_pull_brings_back_an_object_after_every_volume_is_deleted(
    platform: Platform,
) -> None:
    platform.bake("down", "--volumes")

    output = platform.bake("state", "pull")

    assert f"restored {SNAPSHOT}" in output
    platform.up()
    assert platform.read() == "pushed"


def test_a_pull_replaces_what_a_volume_held(platform: Platform) -> None:
    platform.bake("down")

    platform.bake("state", "pull")

    platform.up()
    assert platform.read() == "pushed"


def test_a_pull_refuses_while_the_project_has_containers(platform: Platform) -> None:
    code, output = platform.result("state", "pull")

    assert code == 1
    assert "bake down" in output
    assert platform.read() == "newer"


def test_a_corrupt_archive_fails_the_pull_with_the_volumes_untouched(
    platform: Platform,
) -> None:
    platform.bake("down")
    archive = platform.state / SNAPSHOT
    wrong_checksum = bytearray(archive.read_bytes())
    wrong_checksum[-8] ^= 0xFF
    archive.write_bytes(wrong_checksum)

    code, output = platform.result("state", "pull")

    assert code == 1
    assert SNAPSHOT in output
    platform.up()
    assert platform.read() == "newer"


def test_a_push_with_no_volumes_saves_nothing(platform: Platform) -> None:
    platform.bake("down", "--volumes")

    code, output = platform.result("state", "push", "--label", "empty")

    assert code == 1
    assert "has no volumes to save" in output
    assert [path.name for path in platform.state.iterdir()] == [SNAPSHOT]


def test_down_with_volumes_clears_the_mark_of_an_unfinished_pull(
    platform: Platform,
) -> None:
    platform.bake("down")
    mark = f"{platform.project}_{UNFINISHED}"
    subprocess.run(
        ["docker", "volume", "create", mark]
        + ["--label", f"{PROJECT_LABEL}={platform.project}"]
        + ["--label", f"{VOLUME_LABEL}={UNFINISHED}"],
        check=True,
        capture_output=True,
    )
    code, output = platform.result("state", "push", "--label", "refused")
    assert code == 1
    assert "incomplete" in output

    platform.bake("down", "--volumes")

    platform.up()
    platform.write("fresh")
    platform.bake("state", "push", "--label", "fresh")
