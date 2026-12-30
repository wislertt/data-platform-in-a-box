import os
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from platform_kit.compose import Compose
from platform_kit.images import env_file

COMPOSE_FILE = Path(__file__).parent / "compose.yaml"
PIN_FILE = Path(__file__).parent / "images.yaml"
SERVICE = "spark"


def local_secret(name: str) -> str:
    """The fixed throwaway secret of a local login."""
    return f"{name}-local-secret"


@dataclass(frozen=True)
class SparkCompose:
    """The one-shot Spark of one Compose project."""

    project: str
    jars_dir: Path

    @property
    def container(self) -> str:
        """One name, so a second job cannot start beside a live one and add a day twice."""
        return f"{self.project}-{SERVICE}"

    def env(self) -> dict[str, str]:
        return {
            **os.environ,
            "SPARK_JARS_DIR": str(self.jars_dir.resolve()),
            "PAYMENTS_PASSWORD": local_secret("sa_spark"),
            "POLARIS_CREDENTIAL": f"sa-spark:{local_secret('sa-spark')}",
        }

    def run(
        self,
        jars: Sequence[Path],
        job: str,
        *args: str,
        mounts: Sequence[tuple[Path, str]] = (),
    ) -> int:
        """Run the script `job` of `spark_job/` with `jars` on its class path; return its exit code.

        Each of `mounts` is a path of this computer and where the job reads it.
        """
        class_path = ":".join(f"/jars/{jar.name}" for jar in jars)
        volumes = [
            word
            for path, target in mounts
            for word in ("--volume", f"{path.resolve()}:{target}:ro")
        ]
        command = Compose(self.project, COMPOSE_FILE, env_file(PIN_FILE)).command(
            "run", "--rm", "--no-deps", "-T", "--name", self.container, *volumes, SERVICE,
            "--driver-class-path", class_path, f"/work/{job}", *args,
        )  # fmt: skip
        return subprocess.run(command, env=self.env(), check=False).returncode
