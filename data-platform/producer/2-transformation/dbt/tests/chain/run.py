"""`test-chain`: the dbt tests on the real core and Trino, which the leaf's `test` leaves out."""

import subprocess
import sys
from pathlib import Path

CHAIN = Path(__file__).parent


def chain_command(*pytest_args: str) -> list[str]:
    """What `test-chain` runs, in the leaf's folder. Needs Docker."""
    return ["uv", "run", "pytest", str(CHAIN), "-m", "chain", *pytest_args]


if __name__ == "__main__":
    command = chain_command(*sys.argv[1:])
    sys.exit(subprocess.run(command, cwd=CHAIN.parents[1], check=False).returncode)
