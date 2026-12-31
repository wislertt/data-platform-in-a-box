import subprocess

import yaml
from helpers import LEAF
from platform_kit.images import compose_image_problems, env_file, load_images

from trino_engine import COMPOSE_FILE, PIN_FILE


def test_leaf_compose_files_take_every_image_from_the_leaf_pin_file() -> None:
    assert compose_image_problems(LEAF, load_images(PIN_FILE)) == []


def test_env_file_is_gitignored() -> None:
    result = subprocess.run(
        ["git", "check-ignore", "--quiet", env_file(PIN_FILE)], cwd=LEAF, check=False
    )
    assert result.returncode == 0


def test_trino_has_its_memory_bounds_and_takes_no_store_key() -> None:
    service = yaml.safe_load(COMPOSE_FILE.read_text())["services"]["trino"]

    assert service["mem_limit"] == "2g"
    assert service["environment"] == {
        "TRINO_CREDENTIAL": "${TRINO_CREDENTIAL:-}",
        "JAVA_TOOL_OPTIONS": "-Xmx1G",
    }
    assert "env_file" not in service
