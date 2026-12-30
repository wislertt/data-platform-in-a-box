from pathlib import Path

from bake import Bakebook

from scripts.bakefile.locations import REPO


class StateMixin(Bakebook):
    """The `bake state` commands of the root."""

    # `local` or `github-release`
    state_backend: str = "local"
    state_dir: str = ""

    def state_folder(self, env: str) -> Path:
        """Where the `local` backend keeps `env`'s snapshots: STATE_DIR, else `.state/<env>`."""
        return Path(self.state_dir) if self.state_dir else REPO / ".state" / env
