from collections.abc import Sequence
from datetime import UTC, date, datetime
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
)
from bakelib.spaces.github_actions import ZERV_FLOW
from object_store import DEFAULT_OBJECT_STORE, S3_SERVICE, aws_config_path
from platform_kit.compose import (
    Env,
    current_project,
    env_code,
    project_down_command,
    service_running,
)

from scripts.bakefile.errors import exit_on_error
from scripts.bakefile.handoff import HandoffError, load_volumes, save_volumes
from scripts.bakefile.images import busybox_image
from scripts.bakefile.leaf_scaffold import create_leaf
from scripts.bakefile.locations import (
    BATCH_INGEST_LEAF,
    OBJECT_STORE_LEAF,
    PLATFORM_KIT_LEAF,
    REPO,
    SITE_LEAF,
)
from scripts.bakefile.mixins.checks import ChecksMixin
from scripts.bakefile.mixins.zerv_flow import ZervFlowMixin
from scripts.bakefile.pages import publish
from scripts.bakefile.stages import (
    Stage,
    core_started_if_down,
    stage_leaf_commands,
    stages_to_run,
)

CORE_LEAVES = [OBJECT_STORE_LEAF]
JOB_LEAVES = [PLATFORM_KIT_LEAF, BATCH_INGEST_LEAF, SITE_LEAF]


class BaseRootBakebook(
    ChecksMixin,
    ZervFlowMixin,
    EnvBakebook[GcpLandingZoneEnv],
    ZervFlowFactory,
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
        self.ctx.run(project_down_command(self._project(), volumes))

    @command()
    def e2e(
        self,
        logical_date: Annotated[
            str, typer.Option(help="The logical date to run, as YYYY-MM-DD")
        ],
        stage: Annotated[
            Stage | None,
            typer.Argument(help="Run only this stage (default: every stage)"),
        ] = None,
    ) -> None:
        """Run the stages for one logical date, starting the core first if it is down and stopping it again only then."""
        # the run's one wall clock read, passed into every job as `_loaded_at`
        loaded_at = datetime.now(UTC)
        try:
            day = date.fromisoformat(logical_date)
        except ValueError as error:
            console.error(f"--logical-date: {error}", markup=False)
            raise typer.Exit(1) from error
        project = self._project()
        with core_started_if_down(
            service_running(project, S3_SERVICE),
            up=lambda: self.ctx.run(["bake", "up"]),
            down=lambda: self.down(volumes=False),
        ):
            for current in stages_to_run(stage):
                console.echo(f"stage {current.value}", highlight=False)
                for leaf, *args in stage_leaf_commands(
                    current,
                    day,
                    loaded_at,
                    env=self._env(),
                    project=project,
                    object_store=self.object_store,
                ):
                    self._run_leaf(leaf, *args)

    @command(group_name="handoff", name="save")
    def handoff_save(
        self,
        to: Annotated[Path, typer.Option(help="An empty or new folder to save into")],
    ) -> None:
        """Stop the core and write one archive per volume of its Compose project into `--to`."""
        self.down(volumes=False)
        with exit_on_error(HandoffError):
            saved = save_volumes(
                self._project(), to, busybox_image(self.image_registry)
            )
        console.echo(f"saved volumes {', '.join(saved)} to {to}", highlight=False)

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
                self._project(), source, busybox_image(self.image_registry)
            )
        console.echo(
            f"loaded volumes {', '.join(loaded)} from {source}", highlight=False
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

    def _run_leaf(self, leaf: Path, *args: str) -> None:
        self._sync_leaf(leaf)
        aws_config = str(aws_config_path(REPO, self.local_aws_config))
        site = {"SITE_BASE_PREFIX": self.site_base_prefix} if leaf == SITE_LEAF else {}
        self.ctx.run(
            ["bake", "-C", str(leaf), *args],
            env=spawn_env(leaf, prepend_venv=True)
            | {
                "AWS_CONFIG_FILE": aws_config,
                "AWS_SHARED_CREDENTIALS_FILE": aws_config,
            }
            | site,
        )


def root_bakebook[B: BaseRootBakebook](cls: type[B]) -> B:
    leaves = CORE_LEAVES + JOB_LEAVES
    # the site has no `update`: its npm packages and image are raised by hand
    updated = [str(leaf) for leaf in leaves if leaf != SITE_LEAF]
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
