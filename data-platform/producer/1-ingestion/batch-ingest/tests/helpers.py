import os
import subprocess
import tempfile
import uuid
from pathlib import Path

LEAF = Path(__file__).parent.parent
PROJECT = f"dpbox-test-{uuid.uuid4().hex[:6]}"
# keeps test runs from rewriting the developer's own .aws/config
LOCAL_AWS_CONFIG = Path(tempfile.gettempdir()) / f"{PROJECT}-aws" / "config"
AWS_CONFIG_ENV = {
    "AWS_CONFIG_FILE": str(LOCAL_AWS_CONFIG),
    "AWS_SHARED_CREDENTIALS_FILE": str(LOCAL_AWS_CONFIG),
}


def bake(
    *args: str, cwd: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run `bake` as a developer would, in the session's own Compose project and AWS config."""
    own = {
        k: v
        for k, v in os.environ.items()
        if k not in ("VIRTUAL_ENV", "AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE")
    } | {
        "COMPOSE_PROJECT_NAME": PROJECT,
        "LOCAL_AWS_CONFIG": str(LOCAL_AWS_CONFIG),
        **AWS_CONFIG_ENV,
    }
    return subprocess.run(
        ["bake", *args],
        cwd=cwd,
        env=own | (env or {}),
        capture_output=True,
        text=True,
        check=False,
    )


def bake_ok(*args: str, cwd: Path) -> str:
    result = bake(*args, cwd=cwd)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout + result.stderr
