import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import yaml

COMPOSE_FILE = re.compile(r"(docker-)?compose([.-].*)?\.ya?ml")
IMAGE_VARIABLE = re.compile(r"\$\{(IMAGE_[A-Z0-9_]+):\?[^}]*\}")
SKIPPED_DIRS = {"node_modules"}


@dataclass(frozen=True)
class Image:
    key: str
    repository: str
    tag: str
    digest: str

    @property
    def env_name(self) -> str:
        return "IMAGE_" + self.key.upper().replace("-", "_")

    @property
    def upstream_ref(self) -> str:
        return f"{self.repository}:{self.tag}@{self.digest}"

    def ref(self, registry: str) -> str:
        """The pinned ref under `registry`; an empty registry gives the upstream ref."""
        return f"{registry}/{self.upstream_ref}" if registry else self.upstream_ref


def parse_ref(key: str, ref: str) -> Image:
    name, digest = ref.split("@")
    repository, tag = name.rsplit(":", 1)
    return Image(key=key, repository=repository, tag=tag, digest=digest)


def load_images(pin_file: Path) -> list[Image]:
    pins = yaml.safe_load(pin_file.read_text())
    return [parse_ref(key, ref) for key, ref in pins["images"].items()]


def render_env(images: list[Image], registry: str) -> str:
    return "".join(f"{image.env_name}={image.ref(registry)}\n" for image in images)


def env_file(pin_file: Path) -> Path:
    """Where `write_env` writes the image env file of the leaf that owns `pin_file`."""
    return pin_file.parent / ".env.images"


def write_env(pin_file: Path, registry: str) -> None:
    path = env_file(pin_file)
    # a leaf running beside this one may read the file now, so it is swapped in whole
    partial = path.with_name(f"{path.name}.{os.getpid()}")
    partial.write_text(render_env(load_images(pin_file), registry))
    partial.replace(path)


def compose_files(root: Path) -> Iterator[Path]:
    for directory, dirs, files in os.walk(root):
        dirs[:] = sorted(
            d for d in dirs if not d.startswith(".") and d not in SKIPPED_DIRS
        )
        for name in sorted(files):
            if COMPOSE_FILE.fullmatch(name):
                yield Path(directory) / name


def compose_image_problems(root: Path, images: list[Image]) -> list[str]:
    """Every Compose service under `root` whose image escapes the pin file."""
    known = {image.env_name for image in images}
    problems = []
    for path in compose_files(root):
        services = (yaml.safe_load(path.read_text()) or {}).get("services") or {}
        for name, service in services.items():
            if "image" not in service:
                continue
            where = f"{path.relative_to(root).as_posix()}: service {name}"
            image = service["image"]
            match = IMAGE_VARIABLE.fullmatch(image)
            if match is None:
                problems.append(f"{where} hard-codes image {image}")
            elif match.group(1) not in known:
                problems.append(
                    f"{where} uses {image}, which the pin file does not define"
                )
    return problems
