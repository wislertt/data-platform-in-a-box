import importlib
import pkgutil
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from object_store.users import StoreUser

S3_SERVICE = "store"
S3_CONTAINER_PORT = 9000
CONSOLE_CONTAINER_PORT = 9001
DEFAULT_OBJECT_STORE = "rustfs"


class RunTool(Protocol):
    def __call__(self, script: str, *args: str, stdin: str = "") -> str:
        """What the shell `script` printed in the store's tools container, with `args` as `$1` and on."""
        ...


class ObjectStore(Protocol):
    name: str
    compose_file: Path
    root_user: str
    root_secret: str
    console_path: str | None

    def set_up_users(
        self,
        users: list[StoreUser],
        run_tool: RunTool,
        can_log_in: Callable[[StoreUser], bool],
    ) -> list[str]:
        """Give the store what it lacks of `users`, their secrets and their policies, and return what was made or changed."""
        ...


def options() -> dict[str, ObjectStore]:
    """Each subpackage of `object_store` is one option, exposing its adapter as `STORE`."""
    found = {}
    for module in pkgutil.iter_modules([str(Path(__file__).parent)]):
        if module.ispkg:
            store = importlib.import_module(f"object_store.{module.name}").STORE
            found[store.name] = store
    return found


def get_store(name: str) -> ObjectStore:
    stores = options()
    if name not in stores:
        raise ValueError(f"unknown OBJECT_STORE {name!r}; options: {sorted(stores)}")
    return stores[name]
