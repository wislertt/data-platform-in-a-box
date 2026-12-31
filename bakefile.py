from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Annotated, Unpack

import typer
from bake import (
    CliTask,
    Step,
    SteppedOptions,
    Steps,
    command,
    console,
    spawn_env,
    stepped_command,
)
from bakelib import (
    BaseFactory,
    EnvBakebook,
    EnvBakebooks,
    ForeachCommand,
    GcpLandingZoneEnv,
    LocalMarkdownTrackerFactory,
    MetaBakebook,
    PreCommitSpace,
    PythonSpace,
    RenovateSpace,
    SecurityGitHubActionsSpace,
    ZervFlowFactory,
    ZervFlowGitHubSettingsSpace,
)
from bakelib.spaces.github_actions import ZERV_FLOW
from object_store import DEFAULT_OBJECT_STORE, aws_config_path
from platform_kit.compose import (
    Env,
    current_project,
    env_code,
    project_down_command,
)

from scripts.bakefile.errors import exit_on_error
from scripts.bakefile.handoff import (
    HandoffError,
    deleting_volumes,
    load_volumes,
    save_volumes,
)
from scripts.bakefile.images import busybox_image
from scripts.bakefile.leaf_scaffold import create_leaf
from scripts.bakefile.locations import (
    BATCH_INGEST_LEAF,
    DBT_LEAF,
    OBJECT_STORE_LEAF,
    ORCHESTRATION_LEAF,
    PAYMENTS_SERVICE_LEAF,
    PLATFORM_KIT_LEAF,
    REPO,
    SITE_LEAF,
    TRINO_LEAF,
)
from scripts.bakefile.mixins.checks import ChecksMixin
from scripts.bakefile.mixins.measure import MeasureMixin
from scripts.bakefile.mixins.query import (
    TRINO_SERVICE,
    QueryMixin,
    only_one_trino_query,
    running_principal,
)
from scripts.bakefile.mixins.state import StateMixin
from scripts.bakefile.mixins.zerv_flow import ZervFlowMixin
from scripts.bakefile.pages import publish
from scripts.bakefile.stages import (
    CORE_SERVICES,
    ChainSettings,
    running_services,
    stopped_afterwards,
)

CORE_LEAVES = list(CORE_SERVICES)
JOB_LEAVES = [
    PLATFORM_KIT_LEAF,
    BATCH_INGEST_LEAF,
    SITE_LEAF,
    TRINO_LEAF,
    PAYMENTS_SERVICE_LEAF,
    DBT_LEAF,
    ORCHESTRATION_LEAF,
]


class BaseRootBakebook(
    ChecksMixin,
    ZervFlowMixin,
    QueryMixin,
    MeasureMixin,
    StateMixin,
    ChainSettings,
    EnvBakebook[GcpLandingZoneEnv],
    ZervFlowFactory,
    ZervFlowGitHubSettingsSpace,
    PythonSpace,
    MetaBakebook,
    PreCommitSpace,
    LocalMarkdownTrackerFactory,
    BaseFactory,
    SecurityGitHubActionsSpace,
    RenovateSpace,
):
    bake_manage_content = True
    zerv_flow = ZERV_FLOW
    site_folder: str
    # GitHub Pages serves the repo under its name; a custom domain would make it "/"
    site_base_prefix: str = "/data-platform-in-a-box/"
    compose_project_name: str = ""
    object_store: str = DEFAULT_OBJECT_STORE
    local_aws_config: str = ""
    image_registry: str = ""

    @stepped_command(help="Start the core of the platform and wait until it is healthy")
    def up(self, **_: Unpack[SteppedOptions]) -> Steps[Step]:
        return Steps(
            {
                leaf.name: Step(
                    partial(self._run_leaf, leaf, "up"),
                    help=f"Start the {leaf.name} leaf",
                )
                for leaf in CORE_LEAVES
            }
        )

    @command()
    def down(self, volumes: bool = False) -> None:
        """Stop the core's shared Compose project; with --volumes also delete its data."""
        project = self._project()
        down = project_down_command(project, volumes)
        if not volumes or self.ctx.dry_run:
            self.ctx.run(down)
            return
        with exit_on_error(HandoffError), deleting_volumes(project):
            self.ctx.run(down)

    @command(group_name="handoff", name="save")
    def handoff_save(
        self,
        to: Annotated[Path, typer.Option(help="An empty or new folder to save into")],
    ) -> None:
        """Stop the core and write one archive per volume of its Compose project into `--to`."""
        self.down(volumes=False)
        with exit_on_error(HandoffError):
            saved = save_volumes(
                self._project(),
                to,
                busybox_image(self.image_registry),
                dry_run=self.ctx.dry_run,
            )
        done = "would save" if self.ctx.dry_run else "saved"
        console.echo(f"{done} volumes {', '.join(saved)} to {to}", highlight=False)

    @command(group_name="handoff", name="load")
    def handoff_load(
        self,
        source: Annotated[
            Path,
            typer.Option("--from", help="The folder `bake handoff save` wrote"),
        ],
    ) -> None:
        """Replace the stopped core's volumes with the archives in `--from`; refuse while the core is running."""
        with exit_on_error(HandoffError):
            loaded = load_volumes(
                self._project(),
                source,
                busybox_image(self.image_registry),
                dry_run=self.ctx.dry_run,
            )
        done = "would load" if self.ctx.dry_run else "loaded"
        console.echo(
            f"{done} volumes {', '.join(loaded)} from {source}", highlight=False
        )

    @command(group_name="leaf", name="new")
    def leaf_new(
        self,
        path: Annotated[
            Path, typer.Argument(help="The new leaf's folder, from the repo root")
        ],
        description: Annotated[
            str, typer.Option(help="One sentence on what the leaf does")
        ],
    ) -> None:
        """Create a Python leaf with its pyproject, bakefile and empty package, lock it, and print the steps left by hand."""
        create_leaf(self.ctx, path, description)

    @command()
    def publish_site(
        self,
        site: Annotated[Path, typer.Option(help="The built site to publish")],
    ) -> None:
        """Replace ENV's folder on origin's gh-pages branch with the built site; `p`'s is the root, which keeps the other envs' folders."""
        with exit_on_error(RuntimeError):
            commit = publish(
                REPO,
                site,
                folder=self.site_folder,
                keep=[b.site_folder for b in Root.all()],
            )
        console.echo(
            f"published {site} to gh-pages {self.site_folder or 'the root'} as {commit}",
            highlight=False,
        )

    def _env(self) -> Env:
        return env_code(self.env)

    def _project(self) -> str:
        return current_project(self._env(), REPO, self.compose_project_name)

    @command()
    def console(self) -> None:
        """Print the URL and login of the running object store's web console."""
        self._run_leaf(OBJECT_STORE_LEAF, "console")

    def _get_excluded_folders(self) -> set[str]:
        """The folders `bake clean` and `bake setup-dev` keep: also the snapshots of `bake state`."""
        folders = [REPO / ".state", self.state_folder(self._env()).resolve()]
        return super()._get_excluded_folders() | {
            f"/{folder.relative_to(REPO)}"
            for folder in folders
            if REPO in folder.parents
        }

    def _sync_leaf(self, leaf: Path) -> None:
        """Create a Python leaf's environment when it has none."""
        if (leaf / "pyproject.toml").exists() and not (leaf / ".venv").exists():
            # without it bake runs the leaf in the root's .venv, which lacks the leaf's package
            self.ctx.run(
                ["uv", "sync", "--frozen", "--all-groups", "--all-extras"],
                cwd=leaf,
                env=spawn_env(leaf),
            )

    def _before_foreach(self, name: str, tasks: Sequence[CliTask]) -> None:
        for leaf in CORE_LEAVES + JOB_LEAVES:
            self._sync_leaf(leaf)

    def _leaf_env(self, leaf: Path) -> dict[str, str | None]:
        aws_config = str(aws_config_path(REPO, self.local_aws_config))
        site = {"SITE_BASE_PREFIX": self.site_base_prefix} if leaf == SITE_LEAF else {}
        return (
            spawn_env(leaf, prepend_venv=True)
            | {
                "AWS_CONFIG_FILE": aws_config,
                "AWS_SHARED_CREDENTIALS_FILE": aws_config,
            }
            | site
        )

    def _run_leaf(self, leaf: Path, *args: str) -> None:
        self._sync_leaf(leaf)
        self.ctx.run(["bake", "-C", str(leaf), *args], env=self._leaf_env(leaf))

    @contextmanager
    def _trino_reserved(self, project: str, principal: str) -> Generator[None]:
        """Keep every `bake query trino` waiting, so none stops the Trino in use; refuse one that runs as another principal."""
        with only_one_trino_query(project):
            self._trino_runs_as(project, principal)
            yield

    def _trino_runs_as(self, project: str, principal: str) -> bool:
        """Whether Trino runs, as `principal`; exit 1 when it runs as another one."""
        if TRINO_SERVICE not in running_services(project):
            return False
        if (other := running_principal(project)) != principal:
            console.error(
                f"trino is running as {other}, not {principal}:"
                f" stop it with `bake -C {TRINO_LEAF} down`",
                markup=False,
            )
            raise typer.Exit(1)
        return True

    @contextmanager
    def _trino_running(self, project: str, principal: str) -> Generator[None]:
        """A Trino running as `principal`: one already up, or one started here and stopped afterwards."""
        already_up = self._trino_runs_as(project, principal)
        stops: list[Callable[[], object]] = (
            [] if already_up else [partial(self._run_leaf, TRINO_LEAF, "down")]
        )
        with stopped_afterwards(stops):
            if not already_up:
                self._run_leaf(TRINO_LEAF, "up", "--principal", principal)
            yield

    @contextmanager
    def _trino_up(self, project: str, principal: str) -> Generator[str]:
        """`_trino_running`, with the URL on this computer that reaches it."""
        with self._trino_running(project, principal):
            address = self.ctx.run(
                ["bake", "-C", str(TRINO_LEAF), "address"],
                env=self._leaf_env(TRINO_LEAF),
                capture_output=True,
            )
            url = address.stdout.strip()
            # without a URL dbt would build on DuckDB, and pass
            if not url and not self.ctx.dry_run:
                console.error("the trino leaf gave no address", markup=False)
                raise typer.Exit(1)
            yield url


def root_bakebook[B: BaseRootBakebook](cls: type[B]) -> B:
    leaves = CORE_LEAVES + JOB_LEAVES
    # no `update` there: their packages and images are raised by hand
    by_hand = (SITE_LEAF, PAYMENTS_SERVICE_LEAF, ORCHESTRATION_LEAF)
    updated = [str(x) for x in leaves if x not in by_hand]
    return cls(
        sub_bakebooks=list(map(str, leaves)),
        foreach_commands={
            "lint": ForeachCommand(),
            "test": ForeachCommand(),
            "update": ForeachCommand(args=["-f"], sub_bakebooks=updated, verbose=True),
        },
    )


class RootD(BaseRootBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("d")
    site_folder: str = "d"


class RootN(BaseRootBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("n")
    site_folder: str = "n"


class RootP(BaseRootBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("p")
    site_folder: str = ""


class Root(EnvBakebooks[BaseRootBakebook]):
    d: BaseRootBakebook = root_bakebook(RootD)
    n: BaseRootBakebook = root_bakebook(RootN)
    p: BaseRootBakebook = root_bakebook(RootP)


bakebook = Root.get()
