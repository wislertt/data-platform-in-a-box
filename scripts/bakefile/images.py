import yaml

from scripts.bakefile.locations import REPO

PIN_FILE = REPO / "images.yaml"


def busybox_image(registry: str) -> str:
    """The pinned BusyBox image under `registry`; an empty registry gives the upstream ref."""
    ref = yaml.safe_load(PIN_FILE.read_text())["images"]["busybox"]
    return f"{registry}/{ref}" if registry else ref
