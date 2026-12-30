import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer
from bake import Bakebook, command, console
from platform_kit.compose import Env

from scripts.bakefile.errors import exit_on_error
from scripts.bakefile.handoff import HandoffError, load_volumes, save_volumes
from scripts.bakefile.images import busybox_image
from scripts.bakefile.locations import REPO
from scripts.bakefile.state_store import (
    BackendName,
    Snapshot,
    StateError,
    StateStore,
    state_backend,
)

NO_STATE = "no state saved"
Yes = Annotated[
    bool, typer.Option("--yes", help="Delete them; without it, only name them")
]
AnyProject = Annotated[
    bool,
    typer.Option(
        "--any-project",
        help="Accept a newest snapshot saved from another Compose project, to move state between machines; later pushes then delete the other project's snapshots",
    ),
]


@contextmanager
def _clean_exit() -> Generator[None]:
    """Turn the errors a user can meet into their message and exit code 1."""
    with (
        exit_on_error(StateError),
        exit_on_error(HandoffError),
        exit_on_error(OSError),
    ):
        yield


class StateMixin(Bakebook):
    """The `bake state` commands of the root."""

    state_backend: BackendName = "local"
    state_dir: str = ""

    if TYPE_CHECKING:
        image_registry: str

        def down(self, volumes: bool = False) -> None: ...
        def _env(self) -> Env: ...
        def _project(self) -> str: ...

    def state_folder(self, env: str) -> Path:
        """Where the `local` backend keeps `env`'s snapshots: STATE_DIR, else `.state/<env>`."""
        if self.state_dir:
            return Path(self.state_dir).expanduser()
        return REPO / ".state" / env

    @command(group_name="state", name="push")
    def state_push(
        self,
        label: Annotated[
            str, typer.Option(help="What the state holds, such as its last date")
        ],
        any_project: AnyProject = False,
    ) -> None:
        """Stop the core and save its volumes as the newest snapshot, keeping the newest 3."""
        project = self._project()
        accepted = None if any_project else project
        with _clean_exit():
            store = self._state_store()
            if self.ctx.dry_run:
                planned = store.next_snapshot(label, accepted)
                self.down(volumes=False)
                _say(f"would save {planned.name}")
                return
            with store.locked(), tempfile.TemporaryDirectory() as tmp:
                planned = store.next_snapshot(label, accepted)
                self.down(volumes=False)
                save_volumes(project, Path(tmp), busybox_image(self.image_registry))
                pushed = store.push(Path(tmp), planned, on_saved=_say_saved)
        _say_each("deleted", pushed.deleted)

    @command(group_name="state", name="pull")
    def state_pull(self, any_project: AnyProject = False) -> None:
        """Replace the stopped core's volumes with the newest snapshot; refuse while the core is running."""
        project = self._project()
        accepted = None if any_project else project
        with _clean_exit(), tempfile.TemporaryDirectory() as tmp:
            store = self._state_store()
            if self.ctx.dry_run:
                snapshot = store.pull(Path(tmp), accepted)
                _say(f"would restore {snapshot.name}" if snapshot else NO_STATE)
                return
            with store.locked():
                snapshot = store.pull(Path(tmp), accepted)
                if snapshot is None:
                    _say(NO_STATE)
                    return
                load_volumes(project, Path(tmp), busybox_image(self.image_registry))
        _say(f"restored {snapshot.name}")

    @command(group_name="state", name="list")
    def state_list(self) -> None:
        """Print each snapshot's file name, newest first."""
        with _clean_exit():
            for snapshot in self._state_store().snapshots():
                _say(snapshot.name)

    @command(group_name="state", name="rollback")
    def state_rollback(self, yes: Yes = False) -> None:
        """Delete the newest snapshot, so the next pull restores the one before it."""
        with _clean_exit():
            store = self._state_store()
            shown = store.snapshots()[:1]
            if self._confirmed(store, shown, yes):
                with store.locked():
                    _say_each("deleted", store.rollback(shown))

    @command(group_name="state", name="reset")
    def state_reset(self, yes: Yes = False) -> None:
        """Delete every snapshot of ENV."""
        with _clean_exit():
            store = self._state_store()
            shown = store.snapshots()
            if self._confirmed(store, shown, yes):
                with store.locked():
                    _say_each("deleted", store.reset(shown))

    def _state_store(self) -> StateStore:
        env = self._env()
        backend = state_backend(self.state_backend, self.state_folder(env))
        return StateStore(backend, env)

    def _confirmed(self, store: StateStore, doomed: list[Snapshot], yes: bool) -> bool:
        """Whether to delete `doomed` now; otherwise name them, and exit 1 when `--yes` was missing."""
        if not doomed:
            _say(NO_STATE)
            return False
        if yes and not self.ctx.dry_run:
            return True
        for snapshot in doomed:
            project = store.project_of(snapshot)
            origin = f" of Compose project {project}" if project else ""
            _say(f"would delete {snapshot.name}{origin}")
        if not yes:
            console.error("nothing deleted; pass --yes to delete", markup=False)
            raise typer.Exit(1)
        return False


def _say(line: str) -> None:
    console.echo(line, highlight=False, markup=False, soft_wrap=True)


def _say_saved(snapshot: Snapshot) -> None:
    _say(f"saved {snapshot.name}")


def _say_each(done: str, snapshots: list[Snapshot]) -> None:
    for snapshot in snapshots:
        _say(f"{done} {snapshot.name}")
