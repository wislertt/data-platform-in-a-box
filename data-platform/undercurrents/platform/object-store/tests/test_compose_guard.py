import subprocess

from helpers import LEAF
from platform_kit.images import compose_image_problems, load_images

from object_store.compose import ENV_FILE, PIN_FILE


def test_leaf_compose_files_take_every_image_from_the_leaf_pin_file() -> None:
    assert compose_image_problems(LEAF, load_images(PIN_FILE)) == []


def test_env_file_is_gitignored() -> None:
    result = subprocess.run(
        ["git", "check-ignore", "--quiet", ENV_FILE], cwd=LEAF, check=False
    )
    assert result.returncode == 0
