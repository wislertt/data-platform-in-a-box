"""`bake handoff` against a fake `docker`: a dry run changes nothing, and a load that cannot finish removes nothing or says so; needs no Docker."""

import json
import signal
from collections.abc import Callable
from pathlib import Path

import pytest
from platform_kit.compose import project_name

from tests.fake_docker import FakeDocker, tar_of
from tests.helpers import REPO

PROJECT = f"{project_name('d', REPO)}-handoff-test"
OLD = f"{PROJECT}_old"


@pytest.fixture
def docker(tmp_path: Path) -> FakeDocker:
    """A `docker` holding PROJECT's one volume, OLD."""
    docker = FakeDocker(tmp_path / "fake-docker")
    docker.add_project_volume(PROJECT, "old", "old")
    return docker


def write_manifest(folder: Path, volumes: dict[str, str]) -> None:
    manifest = {"project": PROJECT, "volumes": volumes}
    (folder / "volumes.json").write_text(json.dumps(manifest))


@pytest.fixture
def saved(tmp_path: Path) -> Path:
    """A folder as `bake handoff save` writes it, for the volumes `data` and `store`."""
    folder = tmp_path / "saved"
    folder.mkdir()
    for key in ("data", "store"):
        (folder / f"{key}.tar").write_bytes(tar_of(f"saved {key}"))
    write_manifest(folder, {key: f"{PROJECT}_{key}" for key in ("data", "store")})
    return folder


def load(docker: FakeDocker, saved: Path, *options: str) -> tuple[int, str]:
    return docker.bake(PROJECT, *options, "handoff", "load", "--from", str(saved))


def test_load_replaces_the_projects_volumes(docker: FakeDocker, saved: Path) -> None:
    code, output = load(docker, saved)

    assert code == 0, output
    assert docker.volumes() == [f"{PROJECT}_data", f"{PROJECT}_store"]
    assert docker.content(f"{PROJECT}_store") == "saved store"


def test_a_dry_run_load_names_what_it_would_replace_and_keeps_the_volumes(
    docker: FakeDocker, saved: Path
) -> None:
    docker.go_offline()

    code, output = load(docker, saved, "-n")

    assert code == 0, output
    assert docker.volumes() == [OLD]
    assert f"docker volume rm {OLD}" in output
    assert f"docker volume create {PROJECT}_data" in output
    assert "would load volumes data, store" in output


def test_a_dry_run_save_names_what_it_would_write_and_leaves_the_core_running(
    docker: FakeDocker, tmp_path: Path
) -> None:
    docker.start_core()
    docker.go_offline()
    to = tmp_path / "new"

    code, output = docker.bake(PROJECT, "-n", "handoff", "save", "--to", str(to))

    assert code == 0, output
    assert docker.core_runs()
    assert not to.exists()
    assert f"{OLD}:/volume:ro" in output
    assert f"> {to / 'old.tar'}" in output
    assert "would save volumes old" in output


def assert_refused(docker: FakeDocker, saved: Path, reason: str) -> None:
    before = docker.volumes()

    code, output = load(docker, saved)

    assert code == 1
    assert reason in output
    assert "Traceback" not in output
    assert docker.volumes() == before
    assert docker.content(OLD) == "old"


def test_a_load_whose_image_cannot_be_fetched_keeps_the_volumes(
    docker: FakeDocker, saved: Path
) -> None:
    docker.go_offline()

    assert_refused(docker, saved, "no such host")


@pytest.mark.parametrize("options", [[], ["-n"]])
def test_a_load_that_lacks_an_archive_names_it_and_keeps_the_volumes(
    docker: FakeDocker, saved: Path, options: list[str]
) -> None:
    (saved / "store.tar").unlink()

    code, output = load(docker, saved, *options)

    assert code == 1
    assert "store.tar" in output
    assert "Traceback" not in output
    assert docker.volumes() == [OLD]


def cut(archive: Path) -> None:
    archive.write_bytes(archive.read_bytes()[:700])


def empty(archive: Path) -> None:
    archive.write_bytes(b"")


def junk(archive: Path) -> None:
    archive.write_bytes(b"junk" * 1000)


def unreadable(archive: Path) -> None:
    archive.chmod(0)


@pytest.mark.parametrize("damage", [cut, empty, junk, unreadable])
def test_a_load_of_a_damaged_archive_names_it_and_keeps_the_volumes(
    docker: FakeDocker, saved: Path, damage: Callable[[Path], None]
) -> None:
    damage(saved / "store.tar")

    assert_refused(docker, saved, "store.tar")


def test_a_load_of_no_volumes_is_refused(docker: FakeDocker, saved: Path) -> None:
    write_manifest(saved, {})

    assert_refused(docker, saved, "holds no volumes")


def test_a_load_of_two_archives_into_one_volume_is_refused(
    docker: FakeDocker, saved: Path
) -> None:
    write_manifest(saved, {"data": "same", "store": "same"})

    assert_refused(docker, saved, "same")


@pytest.mark.parametrize("labels", [{}, {"com.docker.compose.project": "other"}])
def test_a_load_over_a_volume_the_project_does_not_own_is_refused(
    docker: FakeDocker, saved: Path, labels: dict[str, str]
) -> None:
    docker.add_volume("shared", "theirs", labels)
    write_manifest(saved, {"data": f"{PROJECT}_data", "store": "shared"})

    assert_refused(docker, saved, "shared")
    assert docker.content("shared") == "theirs"


def test_a_load_replaces_a_volume_the_projects_compose_file_names(
    docker: FakeDocker, saved: Path
) -> None:
    labels = {
        "com.docker.compose.project": PROJECT,
        "com.docker.compose.volume": "store",
    }
    docker.add_volume("named", "old", labels)
    write_manifest(saved, {"data": f"{PROJECT}_data", "store": "named"})

    code, output = load(docker, saved)

    assert code == 0, output
    assert docker.content("named") == "saved store"


def test_a_load_while_another_container_holds_a_volume_removes_none(
    docker: FakeDocker, saved: Path
) -> None:
    held = docker.add_project_volume(PROJECT, "zebra", "held")
    docker.hold(held)

    assert_refused(docker, saved, held)


def save(docker: FakeDocker, to: Path) -> tuple[int, str]:
    return docker.bake(PROJECT, "handoff", "save", "--to", str(to))


def test_a_save_of_a_project_with_no_volumes_writes_nothing(tmp_path: Path) -> None:
    docker = FakeDocker(tmp_path / "fake-docker")

    code, output = save(docker, tmp_path / "new")

    assert code == 1
    assert "has no volumes" in output
    assert not (tmp_path / "new").exists()


def test_a_save_after_a_load_that_failed_half_way_is_refused_until_one_finishes(
    docker: FakeDocker, saved: Path, tmp_path: Path
) -> None:
    docker.fail_on(f"{PROJECT}_store:/volume")

    code, output = load(docker, saved)

    assert code == 1
    assert "incomplete" in output
    assert "Traceback" not in output
    docker.work_again()
    code, output = save(docker, tmp_path / "refused")
    assert code == 1
    assert "bake state pull" in output
    assert load(docker, saved)[0] == 0
    assert save(docker, tmp_path / "saved-again")[0] == 0


def test_a_save_after_a_killed_load_is_refused(
    docker: FakeDocker, saved: Path, tmp_path: Path
) -> None:
    docker.pause_on(f"{PROJECT}_store:/volume ")
    loading = docker.start_bake(PROJECT, "handoff", "load", "--from", str(saved))
    docker.wait_until_paused()
    loading.send_signal(signal.SIGKILL)
    loading.wait()
    docker.resume()

    code, output = save(docker, tmp_path / "refused")

    assert code == 1
    assert "incomplete" in output


def test_a_save_while_a_load_runs_is_refused(
    docker: FakeDocker, saved: Path, tmp_path: Path
) -> None:
    docker.pause_on(f"{PROJECT}_store:/volume ")
    loading = docker.start_bake(PROJECT, "handoff", "load", "--from", str(saved))
    docker.wait_until_paused()

    code, output = save(docker, tmp_path / "refused")

    docker.resume()
    loaded, _ = loading.communicate()
    assert code == 1
    assert "another" in output
    assert loading.returncode == 0, loaded


def test_a_save_during_which_the_core_started_is_refused(
    docker: FakeDocker, tmp_path: Path
) -> None:
    docker.start_core_on(f"{OLD}:/volume")

    code, output = save(docker, tmp_path / "torn")

    assert code == 1
    assert "bake down" in output
    assert not (tmp_path / "torn" / "volumes.json").exists()


def test_a_load_during_which_the_core_started_counts_as_unfinished(
    docker: FakeDocker, saved: Path, tmp_path: Path
) -> None:
    docker.start_core_on(f"{PROJECT}_store:/volume")

    code, output = load(docker, saved)

    assert code == 1
    assert "bake down" in output
    code, output = save(docker, tmp_path / "refused")
    assert code == 1
    assert "incomplete" in output
