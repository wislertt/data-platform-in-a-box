import hashlib
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Env = Literal["d", "n", "p"]


def env_code(env: str) -> Env:
    """`env` as the plain `d`, `n` or `p` the naming functions take."""
    # str() first: an env class such as bakelib's GcpLandingZoneEnv never equals a plain str
    match str(env):
        case "d" | "n" | "p" as code:
            return code
    raise ValueError(f"env {env!r} is not one of d, n or p")


def project_name(env: Env, worktree: Path) -> str:
    """One Compose project per environment and worktree, so two worktrees never share containers."""
    digest = hashlib.sha256(str(worktree.resolve()).encode()).hexdigest()[:4]
    return f"dpbox-{env}-{digest}"


def worktree_root(path: Path) -> Path:
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=path,
        capture_output=True,
        text=True,
        check=True,
    )
    return Path(result.stdout.strip())


def current_project(env: Env, path: Path, override: str = "") -> str:
    """`override` when set, else the project of the worktree that holds `path`."""
    return override or project_name(env, worktree_root(path))


def project_down_command(project: str, volumes: bool) -> list[str]:
    """Stop every component's containers in `project`; with `volumes` also delete its data."""
    return [
        "docker",
        "compose",
        "--project-name",
        project,
        "down",
        *(["--volumes"] if volumes else []),
    ]


def project_network(project: str) -> str:
    """The Docker network of `project`, on which containers reach each other by service name."""
    return f"{project}_default"


def service_running(project: str, service: str) -> bool:
    """Whether `service` is running in `project`."""
    result = subprocess.run(
        ["docker", "compose", "--project-name", project, "ps"]
        + ["--status", "running", "--services"],
        capture_output=True,
        text=True,
        check=True,
    )
    return service in result.stdout.split()


@dataclass(frozen=True)
class Compose:
    """One leaf's Compose file, run in the shared `project` with the leaf's env file."""

    project: str
    compose_file: Path
    env_file: Path

    def command(self, *args: str) -> list[str]:
        return [
            "docker",
            "compose",
            "--project-name",
            self.project,
            "--env-file",
            str(self.env_file),
            "--file",
            str(self.compose_file),
            *args,
        ]

    def up_command(self, *services: str) -> list[str]:
        return self.command("up", "--detach", "--wait", *services)

    def down_command(self, volumes: bool) -> list[str]:
        return self.command("down", *(["--volumes"] if volumes else []))

    def address(
        self, service: str, container_port: int, env: dict[str, str] | None = None
    ) -> str:
        """The `host:port` Compose bound to `service`'s port, for example `127.0.0.1:55012`; `env` adds to the process environment."""
        result = subprocess.run(
            self.command("port", service, str(container_port)),
            env={**os.environ, **(env or {})},
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()
