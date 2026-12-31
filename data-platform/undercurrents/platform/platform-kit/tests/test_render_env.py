from pathlib import Path

from platform_kit.images import load_images, render_env, write_env

DIGEST = "sha256:" + "a" * 64


def write_pins(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "images.yaml"
    path.write_text(text)
    return path


def test_env_file_names_each_image_under_the_registry(tmp_path: Path) -> None:
    pins = write_pins(tmp_path, f"images:\n    rustfs: rustfs/rustfs:1.0.7@{DIGEST}\n")

    env = render_env(load_images(pins), registry="ghcr.io/owner/repo")

    assert env == f"IMAGE_RUSTFS=ghcr.io/owner/repo/rustfs/rustfs:1.0.7@{DIGEST}\n"


def test_empty_registry_names_each_image_by_its_pinned_upstream_ref(
    tmp_path: Path,
) -> None:
    pins = write_pins(
        tmp_path,
        "images:\n"
        f"    rustfs: rustfs/rustfs:1.0.7@{DIGEST}\n"
        f"    rustfs-cli: rustfs/rc:v0.1.38@{DIGEST}\n",
    )

    env = render_env(load_images(pins), registry="")

    assert env == (
        f"IMAGE_RUSTFS=rustfs/rustfs:1.0.7@{DIGEST}\n"
        f"IMAGE_RUSTFS_CLI=rustfs/rc:v0.1.38@{DIGEST}\n"
    )


def test_write_env_writes_the_leaf_pins_beside_its_pin_file(tmp_path: Path) -> None:
    pins = write_pins(tmp_path, f"images:\n    trino: trinodb/trino:484@{DIGEST}\n")

    write_env(pins, registry="")

    env = (tmp_path / ".env.images").read_text()
    assert env == f"IMAGE_TRINO=trinodb/trino:484@{DIGEST}\n"


def test_write_env_replaces_the_file_whole_and_leaves_nothing_beside_it(
    tmp_path: Path,
) -> None:
    pins = write_pins(tmp_path, f"images:\n    trino: trinodb/trino:484@{DIGEST}\n")
    path = tmp_path / ".env.images"
    path.write_text("old")

    with path.open() as reader:
        write_env(pins, registry="")
        assert reader.read() == "old"

    assert path.read_text() == f"IMAGE_TRINO=trinodb/trino:484@{DIGEST}\n"
    assert {file.name for file in tmp_path.iterdir()} == {"images.yaml", ".env.images"}
