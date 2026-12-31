"""The github-release backend against a fake `gh`; what both backends share is in test_state_store.py."""

import json
import re
import signal
import subprocess
from collections.abc import Generator
from pathlib import Path

import pytest

from scripts.bakefile.state_github import LOCK, MAX_BYTES, GitHubReleaseBackend
from scripts.bakefile.state_store import StateError, StateStore
from tests.fake_docker import FakeDocker
from tests.fake_gh import REPO_NAME, TOKEN, FakeGh
from tests.test_state_store import (
    DAYS,
    NAMES,
    OTHER,
    PROJECT,
    cut_in_half,
    names,
    pulled_day,
    push,
    saved_volumes,
    set_state,
)

READ = "releases/tags/state"
UPLOAD = f"upload state {NAMES[3]}"


@pytest.fixture(autouse=True)
def gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeGh:
    gh = FakeGh(tmp_path / "fake-gh")
    gh.use_in(monkeypatch)
    return gh


@pytest.fixture
def backend() -> GitHubReleaseBackend:
    return GitHubReleaseBackend(REPO_NAME)


@pytest.fixture
def store(backend: GitHubReleaseBackend) -> StateStore:
    return StateStore(backend, "d")


@pytest.fixture
def three(gh: FakeGh, store: StateStore, tmp_path: Path) -> dict[str, bytes]:
    """Three pushed snapshots, as their content by name."""
    with store.locked():
        push(store, tmp_path, *DAYS[:3])
    assert gh.names() == NAMES[:3]
    return held(gh)


@pytest.fixture
def ctrl_c_works() -> Generator[None]:
    """Let SIGINT raise KeyboardInterrupt, since a shell's background job starts with it ignored."""
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, before)


def held(gh: FakeGh) -> dict[str, bytes]:
    return {name: gh.content(name) for name in gh.names()}


def deletes(gh: FakeGh) -> list[str]:
    return [call for call in gh.calls() if "DELETE" in call]


def test_the_first_lock_creates_the_release_and_leaves_no_file_in_it(
    gh: FakeGh, store: StateStore
) -> None:
    assert names(store) == []
    assert not gh.release.exists()

    with store.locked():
        assert gh.names() == [LOCK]

    assert gh.release.exists()
    assert gh.names() == []


@pytest.mark.parametrize(
    "how", ["fail", "not-found", "short", "changed", "broken-off", "no-answer"]
)
def test_a_push_whose_upload_fails_keeps_all_three_and_leaves_nothing(
    gh: FakeGh, store: StateStore, tmp_path: Path, three: dict[str, bytes], how: str
) -> None:
    gh.fail_on(UPLOAD, how)

    with store.locked(), pytest.raises(StateError):
        push(store, tmp_path, DAYS[3])

    assert held(gh) == three


def test_what_a_failed_upload_left_and_cannot_be_removed_is_named(
    gh: FakeGh,
    store: StateStore,
    tmp_path: Path,
    three: dict[str, bytes],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    gh.fail_on(UPLOAD, "short")
    planned = store.next_snapshot(DAYS[3], PROJECT)
    saved = saved_volumes(tmp_path / "fourth", DAYS[3])
    monkeypatch.setattr(GitHubReleaseBackend, "_delete", refuse_delete)

    with pytest.raises(StateError, match="not uploaded whole"):
        store.push(saved, planned)

    assert f"{NAMES[3]} may still be in the release" in capfd.readouterr().err
    assert gh.names() == NAMES
    assert three.items() <= held(gh).items()


def refuse_delete(*_: object) -> None:
    raise StateError("no delete now")


def test_an_upload_github_gives_no_checksum_for_is_checked_by_its_size(
    gh: FakeGh, store: StateStore, tmp_path: Path, three: dict[str, bytes]
) -> None:
    gh.fail_on("upload", "no-digest")

    push(store, tmp_path, DAYS[3])

    assert list(three) == NAMES[:3]
    assert gh.names() == NAMES[1:]
    assert pulled_day(store, tmp_path / "pulled") == DAYS[3]


def test_a_push_never_touches_a_snapshot_another_computer_saved_under_its_name(
    gh: FakeGh,
    store: StateStore,
    tmp_path: Path,
    three: dict[str, bytes],
    capfd: pytest.CaptureFixture[str],
) -> None:
    gh.fail_on(UPLOAD, "taken")

    with pytest.raises(StateError, match="already_exists"):
        push(store, tmp_path, DAYS[3])

    assert held(gh) == three | {NAMES[3]: b"theirs"}
    assert "another upload" in capfd.readouterr().err


def test_an_archive_of_2_gib_is_refused_before_the_upload(
    gh: FakeGh, backend: GitHubReleaseBackend, tmp_path: Path, three: dict[str, bytes]
) -> None:
    archive = tmp_path / NAMES[3]
    with archive.open("wb") as file:
        file.truncate(MAX_BYTES)

    with pytest.raises(StateError, match="2 GiB"):
        backend.save(archive)

    assert MAX_BYTES == 2_147_483_648
    assert not [call for call in gh.calls() if UPLOAD in call]
    assert held(gh) == three


def test_reset_deletes_only_this_envs_snapshots(
    gh: FakeGh, store: StateStore, three: dict[str, bytes]
) -> None:
    kept = [
        "notes.txt",
        "state-d-000001-2026-01-01.tar.gz.bak",
        "state-d-1-2026-01-01.tar.gz",
        "state-p-000001-2026-01-01.tar.gz",
        "x-state-d-000001-2026-01-01.tar.gz",
    ]
    for name in kept:
        gh.put(name, b"mine")

    with store.locked():
        deleted = store.reset()

    assert sorted(old.name for old in deleted) == list(three)
    assert held(gh) == dict.fromkeys(kept, b"mine")


def test_a_push_counts_and_deletes_only_its_own_envs_snapshots(
    gh: FakeGh, store: StateStore, tmp_path: Path, three: dict[str, bytes]
) -> None:
    gh.put("state-p-000001-x.tar.gz", b"theirs")

    push(store, tmp_path, DAYS[3])

    assert held(gh).keys() == {*NAMES[1:], "state-p-000001-x.tar.gz"}
    assert len(three) == 3


def test_a_reset_that_fails_part_way_has_deleted_the_oldest_first(
    gh: FakeGh,
    backend: GitHubReleaseBackend,
    store: StateStore,
    three: dict[str, bytes],
) -> None:
    second = backend._assets()[NAMES[1]].id
    gh.fail_on(f"assets/{second}")

    with store.locked(), pytest.raises(StateError, match="502"):
        store.reset()

    assert gh.names() == NAMES[1:3]
    assert len(three) == 3


@pytest.mark.parametrize(
    ("words", "how"),
    [(READ, "fail"), (READ, "not-found"), (f"repos/{REPO_NAME}", "not-found")],
)
def test_a_release_that_cannot_be_read_is_an_error_and_not_an_empty_store(
    gh: FakeGh,
    store: StateStore,
    tmp_path: Path,
    three: dict[str, bytes],
    words: str,
    how: str,
) -> None:
    gh.fail_on(words, how)

    with pytest.raises(StateError):
        store.pull(tmp_path / "pulled", PROJECT)
    with pytest.raises(StateError):
        store.next_snapshot(DAYS[3], PROJECT)
    with pytest.raises(StateError), store.locked():
        pass

    assert held(gh) == three
    assert len([call for call in gh.calls() if "release create" in call]) == 1


def test_a_short_download_is_not_taken_for_a_corrupt_snapshot(
    gh: FakeGh, store: StateStore, tmp_path: Path, three: dict[str, bytes]
) -> None:
    gh.fail_on("release download", "short")

    with pytest.raises(StateError, match="not downloaded whole") as caught:
        store.pull(tmp_path / "pulled", PROJECT)

    assert "rollback" not in str(caught.value)
    assert held(gh) == three


def test_an_unfinished_upload_stops_a_push_and_a_pull_until_a_rollback(
    gh: FakeGh, store: StateStore, tmp_path: Path, three: dict[str, bytes]
) -> None:
    gh.put(NAMES[3], b"", state="starter")

    with pytest.raises(StateError, match="bake state rollback --yes"):
        store.next_snapshot("x", PROJECT)
    with pytest.raises(StateError, match="bake state rollback --yes"):
        store.pull(tmp_path / "refused", PROJECT)

    with store.locked():
        store.rollback()
    assert held(gh) == three
    assert pulled_day(store, tmp_path / "pulled") == DAYS[2]


def test_a_corrupt_newest_snapshot_stops_a_push_until_a_rollback(
    gh: FakeGh, store: StateStore, tmp_path: Path, three: dict[str, bytes]
) -> None:
    broken = tmp_path / NAMES[3]
    broken.write_bytes(three[NAMES[2]])
    cut_in_half(broken)
    gh.put(NAMES[3], broken.read_bytes())

    with pytest.raises(StateError, match="bake state rollback --yes"):
        store.next_snapshot("x", PROJECT)

    store.rollback()
    assert held(gh) == three


def test_a_second_command_is_refused_until_the_first_ends(
    gh: FakeGh, store: StateStore, three: dict[str, bytes]
) -> None:
    other = StateStore(GitHubReleaseBackend(REPO_NAME), "p")

    with (
        store.locked(),
        pytest.raises(StateError, match="another `bake state` command"),
        other.locked(),
    ):
        pass

    with other.locked():
        pass
    assert held(gh) == three


def test_two_commands_that_take_the_lock_at_the_same_moment_do_not_both_get_it(
    gh: FakeGh, store: StateStore
) -> None:
    gh.fail_on("upload", "taken")

    with (
        pytest.raises(StateError, match="another `bake state` command"),
        store.locked(),
    ):
        pass

    assert held(gh) == {LOCK: b"theirs"}


def test_the_lock_a_killed_command_left_is_named_with_the_command_that_frees_it(
    gh: FakeGh, store: StateStore, three: dict[str, bytes]
) -> None:
    gh.put(LOCK, b"theirs")

    with pytest.raises(StateError, match="no job still runs") as caught, store.locked():
        pass

    assert held(gh) == three | {LOCK: b"theirs"}
    subprocess.run(printed_command(str(caught.value)), check=True)
    assert held(gh) == three


def test_a_lock_that_could_not_be_uploaded_starts_nothing_and_leaves_nothing(
    gh: FakeGh, store: StateStore, three: dict[str, bytes]
) -> None:
    gh.fail_on("upload", "short")

    with pytest.raises(StateError, match="not uploaded whole"), store.locked():
        pytest.fail("the command started")

    assert held(gh) == three


def test_a_command_that_fails_frees_the_lock(gh: FakeGh, store: StateStore) -> None:
    with pytest.raises(OSError, match="disk full"), store.locked():
        raise OSError("disk full")

    assert gh.names() == []


def printed_command(message: str) -> list[str]:
    """The `gh` command a message tells the user to run."""
    [command] = re.findall(r"`(gh [^`]+)`", message)
    return command.split()


def test_a_command_that_cannot_free_its_lock_fails_and_says_how_to(
    gh: FakeGh, store: StateStore
) -> None:
    with pytest.raises(StateError, match="lock") as caught, store.locked():
        gh.fail_on("DELETE")

    assert gh.names() == [LOCK]
    gh.work_again()
    free = printed_command(str(caught.value))
    subprocess.run(free, check=True)
    assert gh.names() == []
    with store.locked():
        assert subprocess.run(free, check=False).returncode == 1
        assert gh.names() == [LOCK]


def test_a_lock_github_freed_without_an_answer_counts_as_freed(
    gh: FakeGh, store: StateStore
) -> None:
    with store.locked():
        gh.fail_on("DELETE", "no-answer")

    assert gh.names() == []


@pytest.mark.usefixtures("ctrl_c_works")
def test_ctrl_c_while_the_lock_is_freed_says_how_to_free_it(
    gh: FakeGh, store: StateStore, capfd: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(KeyboardInterrupt), store.locked():
        gh.fail_on("DELETE", "interrupt")

    assert gh.names() == [LOCK]
    gh.work_again()
    subprocess.run(printed_command(capfd.readouterr().err), check=True)
    assert gh.names() == []


def test_a_delete_github_did_without_an_answer_counts_as_done(
    gh: FakeGh, store: StateStore, three: dict[str, bytes]
) -> None:
    gh.fail_on("DELETE", "no-answer")

    assert [old.name for old in store.rollback()] == [NAMES[2]]

    assert list(held(gh)) == NAMES[:2]
    assert len(three) == 3


@pytest.mark.parametrize("read", ["fail", "not-found"])
def test_a_delete_of_unknown_outcome_names_the_snapshot_that_may_be_gone(
    gh: FakeGh, store: StateStore, three: dict[str, bytes], read: str
) -> None:
    script = gh.folder / "gh"
    work = script.read_text().splitlines()[1].removeprefix("exec ")
    fault = json.dumps([read, READ, 0])
    script.write_text(
        "#!/bin/sh\n"
        f"case \"$*\" in *DELETE*) {work}; echo '{fault}' > '{gh.folder}/fault'; exit 1;; esac\n"
        f"{work}\n"
    )

    with pytest.raises(StateError, match=f"{NAMES[2]} may be gone"):
        store.rollback()

    assert list(held(gh)) == NAMES[:2]
    assert len(three) == 3


def test_a_name_the_release_holds_twice_is_refused(
    gh: FakeGh, store: StateStore, three: dict[str, bytes]
) -> None:
    gh.put_twice(NAMES[2], b"theirs")

    with pytest.raises(StateError, match=f"twice.*{NAMES[2]}"):
        store.rollback()

    assert gh.names() == sorted([*three, NAMES[2]])


def test_a_draft_release_is_refused_and_not_taken_for_no_state(
    gh: FakeGh, store: StateStore
) -> None:
    gh.make_draft()

    with pytest.raises(StateError, match="draft"):
        store.snapshots()
    with pytest.raises(StateError, match="draft"), store.locked():
        pass

    assert not [call for call in gh.calls() if "release create" in call]


@pytest.mark.parametrize("name", ["CLICOLOR_FORCE", "GH_FORCE_TTY"])
def test_forced_colours_do_not_reach_gh(
    store: StateStore,
    three: dict[str, bytes],
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    monkeypatch.setenv(name, "1")

    assert names(store) == list(three)[::-1]


@pytest.mark.parametrize(
    "repo",
    ["", "owner", "owner/..", "owner/.", f"https://x-access-token:{TOKEN}@host/o/r"],
)
def test_a_repo_that_is_no_owner_and_name_is_refused_without_its_value(
    repo: str,
) -> None:
    with pytest.raises(StateError, match="owner/name") as caught:
        GitHubReleaseBackend(repo)

    assert TOKEN not in str(caught.value)


@pytest.mark.parametrize("retaken", [False, True])
def test_a_command_whose_lock_was_taken_away_saves_and_deletes_nothing(
    gh: FakeGh,
    store: StateStore,
    tmp_path: Path,
    three: dict[str, bytes],
    backend: GitHubReleaseBackend,
    retaken: bool,
) -> None:
    archive = tmp_path / NAMES[3]
    archive.write_bytes(b"new")

    with pytest.raises(StateError, match="lock was gone before"), store.locked():
        gh.take_away(LOCK)
        if retaken:
            gh.put(LOCK, b"theirs")
        with pytest.raises(StateError, match="lock"):
            backend.names()
        with pytest.raises(StateError, match="lock"):
            backend.load(NAMES[2], tmp_path)
        with pytest.raises(StateError, match="lock"):
            backend.save(archive)
        with pytest.raises(StateError, match="lock"):
            store.pull(tmp_path / "pulled", PROJECT)
        with pytest.raises(StateError, match="lock"):
            push(store, tmp_path, DAYS[3])
        with pytest.raises(StateError, match="lock"):
            store.rollback()
        with pytest.raises(StateError, match="lock"):
            store.reset()

    assert held(gh) == three | ({LOCK: b"theirs"} if retaken else {})


@pytest.mark.parametrize("words", [READ, "upload", "download", "DELETE"])
def test_an_error_shows_no_token_and_no_signed_address(
    gh: FakeGh,
    store: StateStore,
    tmp_path: Path,
    three: dict[str, bytes],
    monkeypatch: pytest.MonkeyPatch,
    words: str,
) -> None:
    monkeypatch.setenv("GH_DEBUG", "api")
    gh.fail_on(words)

    with pytest.raises(StateError, match="502") as caught:
        if words == "DELETE":
            store.rollback()
        elif words == "upload":
            with store.locked():
                pass
        else:
            store.pull(tmp_path / "pulled", PROJECT)

    assert "https://files.invalid/a" in str(caught.value)
    assert "never-to-be-shown" not in str(caught.value)
    assert not [call for call in gh.calls() if TOKEN in call]
    assert held(gh) == three


def test_a_computer_without_gh_is_told_so(
    store: StateStore, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))

    with pytest.raises(StateError, match="not installed"):
        store.snapshots()


@pytest.mark.parametrize(
    "args",
    [
        ["view", "v1.0.0"],
        ["create", "v1.0.0"],
        ["upload", "v1.0.0", "file"],
        ["delete-asset", "v1.0.0", "file", "--yes"],
        ["delete", "v1.0.0", "--yes"],
    ],
)
def test_the_fake_gh_fails_on_any_other_release(args: list[str]) -> None:
    result = subprocess.run(
        ["gh", "release", *args], capture_output=True, text=True, check=False
    )

    assert result.returncode == 1
    assert "only the release `state`" in result.stderr


@pytest.fixture
def docker(tmp_path: Path) -> FakeDocker:
    docker = FakeDocker(tmp_path / "fake-docker")
    for key in ("data", "store"):
        docker.add_project_volume(PROJECT, key, "old")
    return docker


def state(docker: FakeDocker, *args: str, project: str = PROJECT) -> tuple[int, str]:
    return docker.bake(project, "state", *args, STATE_BACKEND="github-release")


def test_bake_state_pushes_lists_pulls_and_deletes_on_the_release(
    docker: FakeDocker, gh: FakeGh
) -> None:
    for day in DAYS:
        code, output = state(docker, "push", "--label", day)
        assert code == 0, output
    assert f"deleted {NAMES[0]}" in output
    set_state(docker, "newer")

    code, output = state(docker, "pull")

    assert code == 0, output
    assert docker.content(f"{PROJECT}_store") == "old"
    code, output = state(docker, "list")
    assert output.split() == NAMES[:0:-1]
    code, output = state(docker, "rollback", "--yes")
    assert code == 0, output
    assert gh.names() == NAMES[1:3]
    code, output = state(docker, "reset", "--yes")
    assert code == 0, output
    assert gh.names() == []
    assert TOKEN not in output


@pytest.mark.parametrize(
    ("args", "code"),
    [
        (["state", "rollback"], 1),
        (["state", "reset"], 1),
        (["-n", "state", "rollback", "--yes"], 0),
        (["-n", "state", "reset", "--yes"], 0),
        (["-n", "state", "push", "--label", "x"], 0),
        (["-n", "state", "pull"], 0),
    ],
)
def test_a_command_without_yes_or_a_dry_run_changes_nothing_on_github(
    docker: FakeDocker,
    gh: FakeGh,
    three: dict[str, bytes],
    args: list[str],
    code: int,
) -> None:
    before = len(gh.calls())

    result, output = docker.bake(PROJECT, *args, STATE_BACKEND="github-release")

    assert result == code, output
    assert "would" in output
    assert held(gh) == three
    assert not [
        call
        for call in gh.calls()[before:]
        if not call.startswith((f"api repos/{REPO_NAME}", "release download"))
    ]


def test_a_push_of_another_project_is_refused_before_it_changes_anything(
    docker: FakeDocker, gh: FakeGh, three: dict[str, bytes]
) -> None:
    docker.add_project_volume(OTHER, "data", "theirs")
    docker.start_core()

    code, output = state(docker, "push", "--label", DAYS[3], project=OTHER)

    assert code == 1
    assert "--any-project" in output
    assert docker.core_runs()
    assert held(gh) == three


@pytest.mark.parametrize(
    "args",
    [["push", "--label", "x"], ["pull"], ["rollback", "--yes"], ["reset", "--yes"]],
)
def test_a_bake_state_command_while_a_push_runs_is_refused(
    docker: FakeDocker, gh: FakeGh, three: dict[str, bytes], args: list[str]
) -> None:
    docker.pause_on(f"{PROJECT}_store:/volume:ro")
    push_fourth = ("state", "push", "--label", DAYS[3])
    pushing = docker.start_bake(PROJECT, *push_fourth, STATE_BACKEND="github-release")
    docker.wait_until_paused(pushing)

    code, output = state(docker, *args)

    docker.resume()
    pushed, _ = pushing.communicate()
    assert pushing.returncode == 0, pushed
    assert code == 1
    assert "another `bake state` command" in output
    assert gh.names() == NAMES[1:]
    assert len(three) == 3


@pytest.mark.parametrize("args", [["push", "--label", DAYS[3]], ["pull"]])
def test_one_wrong_404_while_locked_is_not_taken_for_no_state(
    docker: FakeDocker, gh: FakeGh, three: dict[str, bytes], args: list[str]
) -> None:
    gh.fail_on(READ, "not-found", only=3)

    code, output = state(docker, *args)

    assert code == 1, output
    assert "no state saved" not in output
    assert held(gh) == three


def test_a_push_that_cannot_delete_the_oldest_says_that_it_saved(
    docker: FakeDocker, gh: FakeGh, three: dict[str, bytes]
) -> None:
    gh.fail_on("DELETE", only=1)

    code, output = state(docker, "push", "--label", DAYS[3])

    assert code == 1
    assert f"saved {NAMES[3]}" in output
    assert gh.names() == NAMES
    assert len(three) == 3


@pytest.mark.parametrize("command", ["rollback", "reset"])
def test_a_push_that_ends_just_before_a_delete_locks_loses_nothing(
    docker: FakeDocker, gh: FakeGh, three: dict[str, bytes], command: str
) -> None:
    gh.fail_on(f"upload state {LOCK}", "overtaken")

    code, output = state(docker, command, "--yes")

    assert code == 1, output
    assert "nothing deleted" in output
    assert held(gh) == three | {"state-d-000004-theirs.tar.gz": b"theirs"}


def test_an_empty_env_is_refused(
    docker: FakeDocker, gh: FakeGh, three: dict[str, bytes]
) -> None:
    code, output = docker.bake(
        PROJECT, "state", "reset", "--yes", STATE_BACKEND="github-release", ENV=""
    )

    assert code == 1
    assert "ENV is empty" in output
    assert held(gh) == three


@pytest.mark.parametrize("dry_run", [[], ["-n"]])
def test_a_label_github_would_change_is_refused_with_the_core_running(
    docker: FakeDocker, gh: FakeGh, dry_run: list[str]
) -> None:
    docker.start_core()

    code, _ = docker.bake(
        *(PROJECT, *dry_run, "state", "push", "--label", "v1..2"),
        STATE_BACKEND="github-release",
    )

    assert code == 1
    assert docker.core_runs()
    assert gh.names() == []


def test_a_delete_whose_outcome_is_unclear_says_to_look_before_a_retry(
    docker: FakeDocker, gh: FakeGh, three: dict[str, bytes]
) -> None:
    gh.fail_on("DELETE", only=1)

    code, output = state(docker, "rollback", "--yes")

    assert code == 1
    assert f"the delete of {NAMES[2]} may still finish" in output
    assert "run `bake state list` before you retry" in output
    assert held(gh) == three


@pytest.mark.usefixtures("ctrl_c_works")
def test_ctrl_c_while_a_snapshot_is_deleted_says_to_look_before_a_retry(
    gh: FakeGh,
    store: StateStore,
    three: dict[str, bytes],
    capfd: pytest.CaptureFixture[str],
) -> None:
    gh.fail_on("DELETE", "interrupt", only=1)

    with pytest.raises(KeyboardInterrupt), store.locked():
        store.rollback()

    error = capfd.readouterr().err
    assert f"the delete of {NAMES[2]} may still finish" in error
    assert "run `bake state list` before you retry" in error
    assert held(gh) == three


@pytest.mark.parametrize(
    ("args", "lock_delete", "result"),
    [
        (["push", "--label", DAYS[3]], 2, f"deleted {NAMES[0]}"),
        (["pull"], 1, f"restored {NAMES[2]}"),
    ],
)
def test_a_command_that_only_fails_to_free_its_lock_still_says_what_it_did(
    docker: FakeDocker,
    gh: FakeGh,
    three: dict[str, bytes],
    args: list[str],
    lock_delete: int,
    result: str,
) -> None:
    gh.fail_on("DELETE", only=lock_delete)

    code, output = state(docker, *args)

    assert code == 1
    assert LOCK in gh.names()
    assert result in output
    assert len(three) == 3


def test_a_reset_that_stops_part_way_lists_what_it_deleted(
    docker: FakeDocker, gh: FakeGh, three: dict[str, bytes]
) -> None:
    gh.fail_on("DELETE", only=2)

    code, output = state(docker, "reset", "--yes")

    assert code == 1
    assert [name for name in NAMES if f"deleted {name}" in output] == NAMES[:1]
    assert gh.names() == NAMES[1:3]
    assert len(three) == 3
