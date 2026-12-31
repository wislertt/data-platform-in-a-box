from platform_kit.images import load_images

from scripts.bakefile.locations import REPO

PIN_FILE = REPO / "images.yaml"


def busybox_image(registry: str) -> str:
    """The pinned BusyBox image under `registry`; an empty registry gives the upstream ref."""
    return load_images(PIN_FILE)[0].ref(registry)
