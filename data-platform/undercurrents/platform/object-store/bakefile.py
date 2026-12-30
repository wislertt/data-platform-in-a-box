import json
from pathlib import Path

import typer
from bake import command, console
from bakelib import EnvBakebook, EnvBakebooks, GcpLandingZoneEnv, PythonSpace
from platform_kit.compose import Env, current_project, env_code, project_network
from platform_kit.images import write_env
from platform_kit.naming import platform_buckets

from object_store import (
    DEFAULT_OBJECT_STORE,
    IN_NETWORK_S3_ENDPOINT,
    StoreCompose,
    aws_config_path,
    get_store,
    store_users,
    write_aws_config,
)
from object_store.buckets import can_log_in, create_buckets, s3_client
from object_store.compose import PIN_FILE, StoreToolError


class BaseObjectStoreBakebook(EnvBakebook[GcpLandingZoneEnv], PythonSpace):
    object_store: str = DEFAULT_OBJECT_STORE
    image_registry: str = ""
    compose_project_name: str = ""
    local_aws_config: str = ""

    def _env(self) -> Env:
        return env_code(self.env)

    def _compose(self) -> StoreCompose:
        project = current_project(
            self._env(), Path(__file__).parent, self.compose_project_name
        )
        try:
            store = get_store(self.object_store)
        except ValueError as error:
            console.error(str(error), markup=False)
            raise typer.Exit(1) from error
        return StoreCompose(project, store)

    @command()
    def up(self) -> None:
        """Write the image env file, start the object store named by OBJECT_STORE, wait until it is healthy, write `.aws/config` for it, and create what it lacks of the platform's buckets, users and policies for ENV."""
        compose = self._compose()
        write_env(PIN_FILE, self.image_registry)
        self.ctx.run(compose.up_command(), env=compose.env())
        # a dry run may find a running container, and must not write to it
        if self.ctx.dry_run:
            return
        s3_address = compose.s3_address()
        users = store_users(self._env())
        write_aws_config(
            aws_config_path(Path(__file__).parent, self.local_aws_config),
            compose.store,
            s3_address,
            users,
        )
        # TODO: PR 04 moves bucket creation to Terraform core
        created = create_buckets(
            s3_client(compose.store, s3_address), platform_buckets(self._env())
        )
        changes = [f"created bucket {name}" for name in created]
        try:
            changes += compose.store.set_up_users(
                users, compose.run_tool, lambda user: can_log_in(user, s3_address)
            )
        except StoreToolError as error:
            console.error(str(error), markup=False)
            raise typer.Exit(1) from error
        for change in changes or ["nothing changed"]:
            console.echo(f"store: {change}", highlight=False)

    @command()
    def console(self) -> None:
        """Print the URL and login of the running object store's web console."""
        compose = self._compose()
        url = compose.console_url()
        if url is None:
            console.error(f"{compose.store.name} has no web console")
            raise typer.Exit(1)
        console.echo(url, highlight=False)
        console.echo(
            f"user {compose.store.root_user}, password {compose.store.root_secret}"
        )

    @command()
    def network(self) -> None:
        """Print, as JSON, the Docker network the object store runs on and its S3 endpoint on that network."""
        project = self._compose().project
        printed = {
            "network": project_network(project),
            "s3_endpoint": IN_NETWORK_S3_ENDPOINT,
        }
        console.echo(json.dumps(printed), highlight=False)

    @command()
    def down(self, volumes: bool = False) -> None:
        """Stop the object store and leave other components running; with --volumes also delete its data."""
        compose = self._compose()
        # Compose needs the env file with every pinned image, which an older `up` did not write
        write_env(PIN_FILE, self.image_registry)
        self.ctx.run(compose.down_command(volumes), env=compose.env())


class ObjectStoreD(BaseObjectStoreBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("d")


class ObjectStoreN(BaseObjectStoreBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("n")


class ObjectStoreP(BaseObjectStoreBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("p")


class ObjectStoreLeaf(EnvBakebooks[BaseObjectStoreBakebook]):
    d: BaseObjectStoreBakebook = ObjectStoreD()
    n: BaseObjectStoreBakebook = ObjectStoreN()
    p: BaseObjectStoreBakebook = ObjectStoreP()


bakebook = ObjectStoreLeaf.get()
