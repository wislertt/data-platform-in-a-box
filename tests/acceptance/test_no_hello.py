"""Done check D8: no hello code is left."""

import subprocess

from tests.acceptance.constants import NO_HELLO_PATHS
from tests.helpers import REPO


def test_no_file_says_hello() -> None:
    """D8: `git grep -i hello` over the code, the workflows and the e2e tests has 0 matches."""
    found = subprocess.run(
        ["git", "grep", "--ignore-case", "--count", "hello", "--", *NO_HELLO_PATHS],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )

    # git grep exits 1 for no match, and above 1 when it could not search
    assert found.returncode == 1, (
        f"hello is left in (file:matches):\n{found.stdout}{found.stderr}"
    )
