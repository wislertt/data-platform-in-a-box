from platform_kit.images import load_images

from object_store.compose import PIN_FILE


def test_leaf_pin_file_pins_only_rustfs_and_its_admin_cli() -> None:
    assert [(image.key, image.repository) for image in load_images(PIN_FILE)] == [
        ("rustfs", "rustfs/rustfs"),
        ("rustfs-cli", "rustfs/rc"),
    ]
