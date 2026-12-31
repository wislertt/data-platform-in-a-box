import subprocess
from pathlib import Path

from platform_kit.images import compose_image_problems, env_file, load_images

LEAF = Path(__file__).parent.parent
PIN_FILE = LEAF / "images.yaml"


def test_leaf_compose_files_take_every_image_from_the_leaf_pin_file() -> None:
    assert compose_image_problems(LEAF, load_images(PIN_FILE)) == []


def test_env_file_is_gitignored() -> None:
    result = subprocess.run(
        ["git", "check-ignore", "--quiet", env_file(PIN_FILE)], cwd=LEAF, check=False
    )
    assert result.returncode == 0
