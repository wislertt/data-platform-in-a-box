"""The state store on a temporary folder and a fake `gh`, through its interface and through `bake state`; needs no Docker."""

import gzip
import io
import json
import shutil
import stat
import subprocess
import sys
import tarfile
from collections.abc import Callable
from pathlib import Path

import pytest
from platform_kit.compose import project_name

from scripts.bakefile.state_github import GitHubReleaseBackend
from scripts.bakefile.state_store import (
    LocalBackend,
    Pushed,
    StateBackend,
    StateError,
    StateStore,
)
from tests.fake_docker import FakeDocker, tar_of
from tests.fake_gh import REPO_NAME, FakeGh
from tests.helpers import REPO, loaded_bakebook, run_bake

DAYS = ["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04"]
PROJECT = f"{project_name('d', REPO)}-state-test"
OTHER = f"{PROJECT}-other"
NAMES = [f"state-d-{n:06d}-{day}.tar.gz" for n, day in enumerate(DAYS, start=1)]


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "state"


@pytest.fixture(autouse=True)
def gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeGh:
    gh = FakeGh(tmp_path / "fake-gh")
    gh.use_in(monkeypatch)
    return gh


@pytest.fixture(params=["local", "github-release"])
def backend(request: pytest.FixtureRequest, folder: Path, gh: FakeGh) -> StateBackend:
    if request.param == "local":
        return LocalBackend(folder)
    gh.release.mkdir()
    return GitHubReleaseBackend(REPO_NAME)


@pytest.fixture
def plant(backend: StateBackend, folder: Path, gh: FakeGh) -> Callable[[Path], None]:
    """Put a copy of a file on the backend under its own name, in place of what is there."""

    def on_github(file: Path) -> None:
        if file.name in gh.names():
            gh.take_away(file.name)
        gh.put(file.name, file.read_bytes())

    def in_folder(file: Path) -> None:
        folder.mkdir(exist_ok=True)
        shutil.copyfile(file, folder / file.name)

    return in_folder if isinstance(backend, LocalBackend) else on_github


@pytest.fixture
def store(backend: StateBackend) -> StateStore:
    return StateStore(backend, "d")


def saved_volumes(to: Path, content: str, project: str = PROJECT) -> Path:
    """A folder as `save_volumes` writes it, for one volume of `project` holding `content`."""
    to.mkdir(parents=True)
    (to / "data.tar").write_bytes(tar_of(content))
    manifest = {"project": project, "volumes": {"data": f"{project}_data"}}
    (to / "volumes.json").write_text(json.dumps(manifest))
    return to


def push_folder(store: StateStore, saved: Path, label: str) -> Pushed:
    return store.push(saved, store.next_snapshot(label, PROJECT))


def push(store: StateStore, tmp_path: Path, *days: str) -> None:
    for day in days:
        push_folder(store, saved_volumes(tmp_path / f"saved-{day}", day), day)


def pulled_day(store: StateStore, to: Path) -> str:
    """The content of the volume the next pull restores."""
    store.pull(to, PROJECT)
    with tarfile.open(to / "data.tar") as tar:
        found = tar.extractfile("day")
        assert found is not None
        return found.read().decode()


def names(store: StateStore) -> list[str]:
    return [snapshot.name for snapshot in store.snapshots()]


def files(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


def test_pull_gives_back_the_volumes_push_saved(
    store: StateStore, tmp_path: Path
) -> None:
    push(store, tmp_path, DAYS[0])

    assert names(store) == NAMES[:1]
    assert pulled_day(store, tmp_path / "pulled") == DAYS[0]


def test_pull_with_no_snapshot_gives_none(store: StateStore, tmp_path: Path) -> None:
    assert store.pull(tmp_path / "pulled", PROJECT) is None


def test_the_fourth_push_leaves_the_newest_three(
    store: StateStore, tmp_path: Path
) -> None:
    push(store, tmp_path, *DAYS[:3])

    result = push_folder(store, saved_volumes(tmp_path / "fourth", DAYS[3]), DAYS[3])

    assert result.saved.name == NAMES[3]
    assert [old.name for old in result.deleted] == NAMES[:1]
    assert names(store) == NAMES[:0:-1]
    assert pulled_day(store, tmp_path / "pulled") == DAYS[3]


def cut_volume(saved: Path) -> None:
    whole = (saved / "data.tar").read_bytes()
    (saved / "data.tar").write_bytes(whole[:700])


def cut_volume_in_zeros(saved: Path) -> None:
    """Cut a member that holds zeros, so what is left ends like a whole tar."""
    (saved / "data.tar").write_bytes(tar_of("\0" * 5000)[:2560])


def end_volume_early(saved: Path) -> None:
    """Keep the one whole member and drop the end-of-archive blocks after it."""
    whole = (saved / "data.tar").read_bytes()
    (saved / "data.tar").write_bytes(whole[:1024])


def two_file_tar() -> bytearray:
    """A volume's tar holding `one` and `two`, each 1024 zeros: a header of 512 bytes before each."""
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        for name in ("one", "two"):
            info = tarfile.TarInfo(name)
            info.size = 1024
            tar.addfile(info, io.BytesIO(bytes(1024)))
    return bytearray(data.getvalue())


def damage_second_header(saved: Path) -> None:
    whole = two_file_tar()
    whole[1536] ^= 0xFF
    (saved / "data.tar").write_bytes(whole)


def cut_after_a_file_of_zeros(saved: Path) -> None:
    (saved / "data.tar").write_bytes(two_file_tar()[:3072])


def only_zeros(saved: Path) -> None:
    (saved / "data.tar").write_bytes(bytes(10240))


def drop_volume(saved: Path) -> None:
    (saved / "data.tar").unlink()


def drop_manifest(saved: Path) -> None:
    (saved / "volumes.json").unlink()


def break_manifest(saved: Path) -> None:
    (saved / "volumes.json").write_text('{"project": "dpbox-test"}')


def list_no_volumes(saved: Path) -> None:
    (saved / "volumes.json").write_text('{"project": "dpbox-test", "volumes": {}}')


def name_volume(name: str | None) -> Callable[[Path], None]:
    def damage(saved: Path) -> None:
        manifest = {"project": PROJECT, "volumes": {"data": name}}
        (saved / "volumes.json").write_text(json.dumps(manifest))

    return damage


def drop_project(saved: Path) -> None:
    (saved / "volumes.json").write_text('{"volumes": {"data": "dpbox-test_data"}}')


def list_of_volumes(saved: Path) -> None:
    (saved / "volumes.json").write_text('["dpbox-test_data"]')


DAMAGES = [
    damage_second_header,
    cut_after_a_file_of_zeros,
    only_zeros,
    name_volume(None),
    name_volume("no/slash"),
    name_volume("-v"),
    drop_project,
    list_of_volumes,
    cut_volume,
    cut_volume_in_zeros,
    end_volume_early,
    drop_volume,
    drop_manifest,
    break_manifest,
    list_no_volumes,
]


@pytest.mark.parametrize("damage", DAMAGES)
def test_a_push_of_volumes_a_pull_could_not_restore_keeps_all_three(
    store: StateStore, tmp_path: Path, damage: Callable[[Path], None]
) -> None:
    push(store, tmp_path, *DAYS[:3])
    saved = saved_volumes(tmp_path / "fourth", DAYS[3])
    damage(saved)

    with pytest.raises(StateError):
        push_folder(store, saved, DAYS[3])

    assert names(store) == NAMES[2::-1]


def failing_copy(source: Path, to: Path) -> Path:
    Path(to).write_bytes(Path(source).read_bytes()[:50])
    raise OSError("No space left on device")


def short_copy(source: Path, to: Path) -> Path:
    Path(to).write_bytes(Path(source).read_bytes()[:50])
    return to


@pytest.mark.parametrize("copy", [failing_copy, short_copy])
def test_a_push_that_fails_half_way_keeps_all_three_and_leaves_no_part(
    folder: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    copy: Callable[[Path, Path], Path],
) -> None:
    store = StateStore(LocalBackend(folder), "d")
    push(store, tmp_path, *DAYS[:3])

    with monkeypatch.context() as patched:
        patched.setattr(shutil, "copyfile", copy)
        with pytest.raises((OSError, StateError)):
            push(store, tmp_path, DAYS[3])

    assert files(folder) == NAMES[:3]


@pytest.mark.parametrize("label", ["", "a/b", "../x", "a b", "a\n"])
def test_a_label_that_cannot_be_in_a_file_name_is_refused(
    store: StateStore, tmp_path: Path, label: str
) -> None:
    with pytest.raises(StateError, match="label"):
        push_folder(store, saved_volumes(tmp_path / "saved", "x"), label)

    assert names(store) == []


def test_a_push_never_replaces_a_saved_snapshot(
    store: StateStore, tmp_path: Path
) -> None:
    planned = store.next_snapshot("same", PROJECT)
    store.push(saved_volumes(tmp_path / "first", "first"), planned)

    with pytest.raises(StateError, match=planned.name):
        store.push(saved_volumes(tmp_path / "second", "second"), planned)

    assert pulled_day(store, tmp_path / "pulled") == "first"


@pytest.mark.parametrize("label", ["v1..2", "v1.", "."])
def test_a_label_github_would_change_is_refused_on_both_backends(
    store: StateStore, label: str
) -> None:
    with pytest.raises(StateError, match="dot"):
        store.next_snapshot(label, PROJECT)


def test_a_push_after_the_last_number_is_refused(
    backend: StateBackend,
    store: StateStore,
    tmp_path: Path,
    plant: Callable[[Path], None],
) -> None:
    push(store, tmp_path, DAYS[0])
    last = tmp_path / "state-d-999999-last.tar.gz"
    backend.load(NAMES[0], tmp_path).rename(last)
    plant(last)

    with pytest.raises(StateError, match="no number is left"):
        store.next_snapshot("x", PROJECT)


def test_a_rollback_or_reset_of_other_snapshots_than_the_shown_ones_is_refused(
    store: StateStore, tmp_path: Path
) -> None:
    push(store, tmp_path, *DAYS[:2])
    shown = store.snapshots()
    push(store, tmp_path, DAYS[2])

    with pytest.raises(StateError, match="nothing deleted"):
        store.rollback(shown[:1])
    with pytest.raises(StateError, match="nothing deleted"):
        store.reset(shown)

    assert names(store) == NAMES[2::-1]
    assert store.rollback(store.snapshots()[:1])[0].name == NAMES[2]
    assert len(store.reset(shown)) == 2


def test_a_push_says_what_it_saved_before_it_deletes(
    store: StateStore, tmp_path: Path
) -> None:
    push(store, tmp_path, *DAYS[:3])
    there: list[list[str]] = []
    saved = saved_volumes(tmp_path / "fourth", DAYS[3])
    planned = store.next_snapshot(DAYS[3], PROJECT)

    store.push(saved, planned, on_saved=lambda _: there.append(names(store)))

    assert there == [NAMES[::-1]]


def test_only_the_owner_can_read_a_snapshot(folder: Path, tmp_path: Path) -> None:
    push(StateStore(LocalBackend(folder), "d"), tmp_path, DAYS[0])

    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / NAMES[0]).stat().st_mode) == 0o600


def run_and_die(code: str, *args: object) -> None:
    """Run `code`, which must end by killing its own process."""
    head = "import os, shutil, signal, sys\nfrom pathlib import Path\n"
    head += "from scripts.bakefile.state_store import LocalBackend\n"
    command = [sys.executable, "-c", head + code, *map(str, args)]
    result = subprocess.run(command, cwd=REPO, check=False)
    assert result.returncode == -9


def test_what_a_killed_push_left_is_gone_after_the_next_command(
    folder: Path, tmp_path: Path
) -> None:
    store = StateStore(LocalBackend(folder), "d")
    push(store, tmp_path, DAYS[0])
    archive = tmp_path / NAMES[1]
    archive.write_bytes(b"half")
    run_and_die(
        "def copy(source, to):\n"
        "    Path(to).write_bytes(b'ha')\n"
        "    os.kill(os.getpid(), signal.SIGKILL)\n"
        "shutil.copyfile = copy\n"
        "LocalBackend(Path(sys.argv[1])).save(Path(sys.argv[2]))\n",
        folder,
        archive,
    )
    assert names(store) == NAMES[:1]

    with store.locked():
        pass

    assert files(folder) == NAMES[:1]


def test_a_second_command_on_the_same_folder_is_refused_until_the_first_ends(
    folder: Path,
) -> None:
    first = StateStore(LocalBackend(folder), "d")
    second = StateStore(LocalBackend(folder), "p")

    with (
        first.locked(),
        pytest.raises(StateError, match="another"),
        second.locked(),
    ):
        pass

    with second.locked():
        pass


def test_a_killed_command_leaves_the_folder_free(
    folder: Path, store: StateStore
) -> None:
    run_and_die(
        "with LocalBackend(Path(sys.argv[1])).locked():\n"
        "    os.kill(os.getpid(), signal.SIGKILL)\n",
        folder,
    )

    with store.locked():
        pass


def test_a_push_onto_a_corrupt_newest_snapshot_is_refused_until_a_rollback(
    folder: Path, tmp_path: Path
) -> None:
    store = StateStore(LocalBackend(folder), "d")
    push(store, tmp_path, *DAYS[:3])
    cut_in_half(folder / NAMES[2])

    with pytest.raises(StateError, match="bake state rollback"):
        store.next_snapshot(DAYS[3], PROJECT)

    store.rollback()
    push(store, tmp_path, DAYS[3])
    assert names(store) == ["state-d-000003-2026-01-04.tar.gz", NAMES[1], NAMES[0]]


def test_another_projects_newest_snapshot_refuses_a_push_and_a_pull(
    store: StateStore, tmp_path: Path
) -> None:
    push(store, tmp_path, DAYS[0])

    with pytest.raises(StateError, match="--any-project"):
        store.next_snapshot(DAYS[1], OTHER)
    with pytest.raises(StateError, match="--any-project"):
        store.pull(tmp_path / "refused", OTHER)

    assert names(store) == NAMES[:1]


def test_any_project_lets_a_push_and_a_pull_cross_projects(
    store: StateStore, tmp_path: Path
) -> None:
    push(store, tmp_path, DAYS[0])
    saved = saved_volumes(tmp_path / "other", DAYS[1], OTHER)

    store.push(saved, store.next_snapshot(DAYS[1], None))

    assert names(store) == NAMES[1::-1]
    assert store.pull(tmp_path / "pulled", None) == store.snapshots()[0]


def flip_last_checksum(archive: Path) -> None:
    whole = bytearray(archive.read_bytes())
    whole[-8] ^= 0xFF
    archive.write_bytes(whole)


def cut_in_half(archive: Path) -> None:
    whole = archive.read_bytes()
    archive.write_bytes(whole[: len(whole) // 2])


def not_an_archive(archive: Path) -> None:
    archive.write_bytes(b"not gzip")


def gzip_of_no_tar(archive: Path) -> None:
    archive.write_bytes(gzip.compress(b"not a tar" * 200))


@pytest.mark.parametrize(
    "corrupt", [flip_last_checksum, cut_in_half, not_an_archive, gzip_of_no_tar]
)
def test_a_corrupt_archive_fails_the_pull(
    backend: StateBackend,
    store: StateStore,
    tmp_path: Path,
    plant: Callable[[Path], None],
    corrupt: Callable[[Path], None],
) -> None:
    push(store, tmp_path, DAYS[0])
    snapshot = backend.load(NAMES[0], tmp_path)
    corrupt(snapshot)
    plant(snapshot)

    with pytest.raises(StateError, match=f"{NAMES[0]} is not a usable snapshot"):
        store.pull(tmp_path / "pulled", PROJECT)


def test_rollback_then_pull_gives_the_older_snapshot(
    store: StateStore, tmp_path: Path
) -> None:
    push(store, tmp_path, *DAYS[:3])

    deleted = store.rollback()

    assert [old.name for old in deleted] == [NAMES[2]]
    assert names(store) == NAMES[1::-1]
    assert pulled_day(store, tmp_path / "pulled") == DAYS[1]


def test_the_push_after_a_rollback_takes_a_number_no_snapshot_has(
    store: StateStore, tmp_path: Path
) -> None:
    push(store, tmp_path, *DAYS)
    store.rollback()

    push(store, tmp_path, "again")

    assert names(store) == ["state-d-000004-again.tar.gz", NAMES[2], NAMES[1]]


def test_reset_deletes_only_this_envs_snapshots(folder: Path, tmp_path: Path) -> None:
    store = StateStore(LocalBackend(folder), "d")
    push(store, tmp_path, *DAYS[:2])
    kept = [
        "notes.txt",
        "state-d-000001-2026-01-01.tar.gz.bak",
        "state-d-1-2026-01-01.tar.gz",
        "state-p-000001-2026-01-01.tar.gz",
        "x-state-d-000001-2026-01-01.tar.gz",
    ]
    for name in kept:
        (folder / name).write_text("mine")
    (folder / "state-d-000009-folder.tar.gz").mkdir()

    deleted = store.reset()

    assert sorted(old.name for old in deleted) == NAMES[:2]
    assert files(folder) == sorted([*kept, "state-d-000009-folder.tar.gz"])


class SecondDeleteFails(LocalBackend):
    def delete(self, name: str) -> None:
        if len(self.names()) < len(DAYS[:3]):
            raise OSError("disk gone")
        super().delete(name)


def test_a_reset_that_fails_part_way_has_deleted_the_oldest_first(
    folder: Path, tmp_path: Path
) -> None:
    store = StateStore(SecondDeleteFails(folder), "d")
    push(store, tmp_path, *DAYS[:3])

    with pytest.raises(OSError, match="disk gone"):
        store.reset()

    assert names(store) == NAMES[2:0:-1]


def test_a_push_does_not_count_or_delete_another_envs_snapshots(
    folder: Path, tmp_path: Path
) -> None:
    push(StateStore(LocalBackend(folder), "p"), tmp_path / "p", DAYS[0])

    push(StateStore(LocalBackend(folder), "d"), tmp_path / "d", *DAYS)

    assert files(folder) == [*NAMES[1:], "state-p-000001-2026-01-01.tar.gz"]


def bake_state(folder: Path, *args: str, **env: str) -> tuple[int, str]:
    unreachable_docker = {"DOCKER_HOST": "unix:///nonexistent/docker.sock"}
    settings = {
        "ENV": "d",
        "COMPOSE_PROJECT_NAME": PROJECT,
        "STATE_BACKEND": "local",
        "STATE_DIR": str(folder),
    }
    return run_bake(*args, env=settings | unreachable_docker | env)


@pytest.fixture
def three_pushed(folder: Path, tmp_path: Path) -> Path:
    push(StateStore(LocalBackend(folder), "d"), tmp_path, *DAYS[:3])
    return folder


def test_state_list_prints_each_file_name_newest_first(three_pushed: Path) -> None:
    code, output = bake_state(three_pushed, "state", "list")

    assert code == 0, output
    assert output.split() == NAMES[2::-1]


@pytest.mark.parametrize(
    ("command", "named"), [("rollback", NAMES[2:3]), ("reset", NAMES[:3])]
)
def test_a_delete_without_yes_names_the_snapshots_keeps_them_and_exits_1(
    three_pushed: Path, command: str, named: list[str]
) -> None:
    code, output = bake_state(three_pushed, "state", command)

    assert code == 1
    assert "--yes" in output
    assert [name for name in NAMES if name in output] == named
    assert output.count(f"of Compose project {PROJECT}") == len(named)
    assert files(three_pushed) == NAMES[:3]


@pytest.mark.parametrize(("command", "left"), [("rollback", NAMES[:2]), ("reset", [])])
def test_a_delete_with_yes_deletes_them(
    three_pushed: Path, command: str, left: list[str]
) -> None:
    code, output = bake_state(three_pushed, "state", command, "--yes")

    assert code == 0, output
    assert files(three_pushed) == left


@pytest.mark.parametrize("command", ["rollback", "reset"])
def test_a_dry_run_with_yes_deletes_nothing(three_pushed: Path, command: str) -> None:
    code, output = bake_state(three_pushed, "-n", "state", command, "--yes")

    assert code == 0, output
    assert "would delete" in output
    assert files(three_pushed) == NAMES[:3]


@pytest.mark.parametrize("args", [["pull"], ["push", "--label", "x"]])
def test_a_dry_run_push_or_pull_reaches_no_volume_and_saves_nothing(
    three_pushed: Path, args: list[str]
) -> None:
    code, output = bake_state(three_pushed, "-n", "state", *args)

    assert code == 0, output
    assert "would" in output
    assert files(three_pushed) == NAMES[:3]


def test_state_pull_with_no_snapshot_says_so_and_exits_0(folder: Path) -> None:
    code, output = bake_state(folder, "state", "pull")

    assert code == 0, output
    assert "no state saved" in output


def test_state_push_refuses_a_bad_label_before_it_stops_the_core(folder: Path) -> None:
    code, output = bake_state(folder, "state", "push", "--label", "a/b")

    assert code == 1
    assert "label" in output
    assert "docker" not in output


def test_a_mistyped_backend_is_refused(three_pushed: Path) -> None:
    code, output = bake_state(
        three_pushed, "state", "reset", "--yes", STATE_BACKEND="github-releases"
    )

    assert code != 0
    assert "state_backend" in output
    assert files(three_pushed) == NAMES[:3]


def test_the_default_backend_is_local(three_pushed: Path, gh: FakeGh) -> None:
    env = {"ENV": "d", "STATE_DIR": str(three_pushed)}

    code, output = run_bake("state", "list", env=env, unset=("STATE_BACKEND",))

    assert code == 0, output
    assert output.split() == NAMES[2::-1]
    assert gh.calls() == []


@pytest.mark.parametrize("repo", ["", "no-owner", "a/b/c", "../x"])
def test_the_github_release_backend_without_a_repo_is_refused(
    three_pushed: Path, gh: FakeGh, repo: str
) -> None:
    code, output = bake_state(
        *(three_pushed, "state", "reset", "--yes"),
        STATE_BACKEND="github-release",
        GITHUB_REPOSITORY=repo,
    )

    assert code == 1
    assert "GITHUB_REPOSITORY" in output
    assert gh.calls() == []
    assert files(three_pushed) == NAMES[:3]


@pytest.mark.parametrize("args", [["list"], ["pull"], ["reset", "--yes"]])
def test_a_state_dir_that_is_a_file_is_refused(tmp_path: Path, args: list[str]) -> None:
    (tmp_path / "file").write_text("mine")

    code, output = bake_state(tmp_path / "file", "state", *args)

    assert code == 1
    assert "is not a folder" in output
    assert "Traceback" not in output


def test_a_state_dir_under_the_home_folder_can_be_written_with_a_tilde(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("STATE_DIR", "~/snapshots")
    bakebook = loaded_bakebook(monkeypatch, REPO / "bakefile.py", "d")

    assert bakebook.state_folder("d") == tmp_path / "snapshots"


@pytest.mark.parametrize(
    ("state_dir", "kept"),
    [
        ("", {"/.state", "/.state/d"}),
        (str(REPO / ".cache/snapshots"), {"/.state", "/.cache/snapshots"}),
        ("/elsewhere", {"/.state"}),
        (str(REPO), {"/.state"}),
    ],
)
def test_clean_and_setup_dev_keep_the_snapshots(
    monkeypatch: pytest.MonkeyPatch, state_dir: str, kept: set[str]
) -> None:
    monkeypatch.setenv("STATE_DIR", state_dir)
    bakebook = loaded_bakebook(monkeypatch, REPO / "bakefile.py", "d")

    excluded = bakebook._get_default_exclude_patterns()

    assert {path for path in excluded if "state" in path or "snapshots" in path} == kept
    assert "/." not in excluded


@pytest.fixture
def docker(tmp_path: Path) -> FakeDocker:
    """A `docker` whose PROJECT has the volumes `data` and `store`, holding "old"."""
    docker = FakeDocker(tmp_path / "fake-docker")
    for key in ("data", "store"):
        docker.add_project_volume(PROJECT, key, "old")
    return docker


def set_state(docker: FakeDocker, content: str) -> None:
    for key in ("data", "store"):
        volume = docker.folder / "volumes" / f"{PROJECT}_{key}" / "content"
        volume.write_bytes(tar_of(content))


def state(
    docker: FakeDocker, folder: Path, *args: str, project: str = PROJECT
) -> tuple[int, str]:
    env = {"STATE_BACKEND": "local", "STATE_DIR": str(folder)}
    return docker.bake(project, "state", *args, **env)


def push_state(docker: FakeDocker, folder: Path, *days: str) -> None:
    for day in days:
        code, output = state(docker, folder, "push", "--label", day)
        assert code == 0, output


def test_state_pull_restores_what_state_push_saved(
    docker: FakeDocker, folder: Path
) -> None:
    push_state(docker, folder, DAYS[0])
    set_state(docker, "newer")

    code, output = state(docker, folder, "pull")

    assert code == 0, output
    assert docker.volumes() == [f"{PROJECT}_data", f"{PROJECT}_store"]
    assert docker.content(f"{PROJECT}_store") == "old"


def test_a_push_after_a_pull_that_failed_half_way_is_refused_until_a_pull_finishes(
    docker: FakeDocker, folder: Path, tmp_path: Path
) -> None:
    push(StateStore(LocalBackend(folder), "d"), tmp_path, *DAYS[:2])
    push_state(docker, folder, DAYS[2])
    docker.fail_on(f"{PROJECT}_store:/volume ")
    code, output = state(docker, folder, "pull")
    assert code == 1
    assert "incomplete" in output
    docker.work_again()

    code, output = state(docker, folder, "push", "--label", DAYS[3])

    assert code == 1
    assert "bake state pull" in output
    assert files(folder) == NAMES[:3]
    assert state(docker, folder, "pull")[0] == 0
    push_state(docker, folder, DAYS[3])


@pytest.mark.parametrize(
    "args",
    [["push", "--label", "x"], ["pull"], ["rollback", "--yes"], ["reset", "--yes"]],
)
def test_a_state_command_while_a_push_runs_is_refused(
    docker: FakeDocker, folder: Path, args: list[str]
) -> None:
    push_state(docker, folder, DAYS[0])
    docker.pause_on(f"{PROJECT}_store:/volume:ro")
    env = {"STATE_BACKEND": "local", "STATE_DIR": str(folder)}
    pushing = docker.start_bake(PROJECT, "state", "push", "--label", DAYS[1], **env)
    docker.wait_until_paused(pushing)

    code, output = state(docker, folder, *args)

    docker.resume()
    pushed, _ = pushing.communicate()
    assert code == 1
    assert "another `bake state` command" in output
    assert pushing.returncode == 0, pushed
    assert files(folder) == NAMES[:2]


def test_a_push_over_another_projects_snapshot_is_refused_with_the_core_running(
    docker: FakeDocker, folder: Path
) -> None:
    push_state(docker, folder, DAYS[0])
    docker.add_project_volume(OTHER, "data", "theirs")
    docker.start_core()
    push_other = ("push", "--label", DAYS[1])

    code, output = state(docker, folder, *push_other, project=OTHER)

    assert code == 1
    assert "--any-project" in output
    assert docker.core_runs()
    assert files(folder) == NAMES[:1]
    code, output = state(docker, folder, *push_other, "--any-project", project=OTHER)
    assert code == 0, output
    assert files(folder) == NAMES[:2]


def test_a_pull_of_another_projects_snapshot_needs_any_project(
    docker: FakeDocker, folder: Path
) -> None:
    push_state(docker, folder, DAYS[0])
    docker.add_project_volume(OTHER, "data", "theirs")

    code, output = state(docker, folder, "pull", project=OTHER)

    assert code == 1
    assert "--any-project" in output
    assert "STATE_DIR" in output
    assert f"delete the snapshots of {PROJECT}" in output
    assert docker.content(f"{OTHER}_data") == "theirs"
    code, output = state(docker, folder, "pull", "--any-project", project=OTHER)
    assert code == 0, output
    assert docker.content(f"{OTHER}_store") == "old"
    assert docker.content(f"{PROJECT}_store") == "old"


def test_a_push_on_a_corrupt_newest_snapshot_keeps_the_good_ones_and_the_core(
    docker: FakeDocker, folder: Path, tmp_path: Path
) -> None:
    push(StateStore(LocalBackend(folder), "d"), tmp_path, *DAYS[:2])
    push_state(docker, folder, DAYS[2])
    cut_in_half(folder / NAMES[2])
    docker.start_core()

    code, output = state(docker, folder, "push", "--label", "x")

    assert code == 1
    assert "bake state rollback --yes" in output
    assert docker.core_runs()
    assert files(folder) == NAMES[:3]
    assert state(docker, folder, "rollback", "--yes")[0] == 0
    push_state(docker, folder, "x")


def test_a_push_that_docker_fails_shows_its_message_and_saves_nothing(
    docker: FakeDocker, folder: Path
) -> None:
    docker.go_offline()

    code, output = state(docker, folder, "push", "--label", "x")

    assert code == 1
    assert "no such host" in output
    assert "Traceback" not in output
    assert files(folder) == []
