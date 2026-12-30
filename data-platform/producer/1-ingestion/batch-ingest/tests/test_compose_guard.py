import subprocess

from helpers import LEAF
from platform_kit.images import compose_image_problems, env_file, load_images

from batch_ingest.spark import PIN_FILE


def test_leaf_compose_files_take_every_image_from_the_leaf_pin_file() -> None:
    assert compose_image_problems(LEAF, load_images(PIN_FILE)) == []


def test_env_file_and_jar_cache_are_gitignored() -> None:
    for path in (env_file(PIN_FILE), LEAF / ".jars" / "some.jar"):
        ignored = subprocess.run(
            ["git", "check-ignore", "--quiet", path], cwd=LEAF, check=False
        )
        assert ignored.returncode == 0, path
