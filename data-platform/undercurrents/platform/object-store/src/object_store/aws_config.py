from pathlib import Path

from platform_kit.compose import worktree_root

from object_store.store import ObjectStore
from object_store.users import StoreUser


def aws_config_path(path: Path, override: str = "") -> Path:
    """`override` when set, else `.aws/config` at the root of the worktree that holds `path`."""
    return Path(override) if override else worktree_root(path) / ".aws" / "config"


def _section(header: str, user: str, secret: str, s3_address: str) -> str:
    return (
        f"[{header}]\n"
        f"aws_access_key_id = {user}\n"
        f"aws_secret_access_key = {secret}\n"
        "region = us-east-1\n"
        f"endpoint_url = http://{s3_address}\n"
        "s3 =\n"
        "    addressing_style = path\n"
    )


def render_aws_config(
    store: ObjectStore, s3_address: str, users: list[StoreUser]
) -> str:
    """The root login as `default` and a profile per user that vends nothing, readable as both the AWS config and credentials file."""
    sections = [("default", store.root_user, store.root_secret)]
    for user in users:
        if not user.vends:
            # a config file names the section `profile <name>`, a credentials file `<name>`
            for header in (f"profile {user.name}", user.name):
                sections.append((header, user.name, user.secret))
    return "\n".join(_section(*section, s3_address) for section in sections)


def write_aws_config(
    path: Path, store: ObjectStore, s3_address: str, users: list[StoreUser]
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # it holds the store's root key; `touch` leaves the mode of an existing file as it is
    path.touch(mode=0o600)
    path.chmod(0o600)
    path.write_text(render_aws_config(store, s3_address, users))
