"""The `docker` that `FakeDocker` puts on PATH; it starts once per docker command, so it imports the standard library only."""

import io
import json
import sys
import tarfile
import time
from itertools import pairwise
from pathlib import Path

PROJECT_LABEL = "com.docker.compose.project"
VOLUME_LABEL = "com.docker.compose.volume"
HOLDER = "debug-shell"


def tar_of(content: str) -> bytes:
    """What `tar -cf - .` writes for a volume holding one file, `day`."""
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        info = tarfile.TarInfo("day")
        info.size = len(content)
        tar.addfile(info, io.BytesIO(content.encode()))
    return data.getvalue()


def option(args: list[str], name: str, start: str) -> str | None:
    """The value of the option `name` that starts with `start`, without that start."""
    for flag, value in pairwise(args):
        if flag == name and value.startswith(start):
            return value.removeprefix(start)
    return None


def fail(message: str) -> None:
    sys.exit(f"fake docker: {message}")


def list_volumes(volumes: Path, args: list[str]) -> None:
    project = option(args, "--filter", f"label={PROJECT_LABEL}=")
    for volume in sorted(volumes.iterdir()):
        labels = json.loads((volume / "labels").read_text())
        if project in (None, labels.get(PROJECT_LABEL)):
            key = f" {labels.get(VOLUME_LABEL, '')}" if project else ""
            print(volume.name + key)


def list_containers(folder: Path, args: list[str]) -> None:
    held = folder / "held"
    volume = option(args, "--filter", "volume=")
    if volume is None and (folder / "containers").exists():
        print("c0ffee")
    if volume is not None and held.exists() and held.read_text() == volume:
        print("beef" if "{{.Names}}" not in args else HOLDER)


def remove_volume(folder: Path, name: str) -> None:
    held = folder / "held"
    if held.exists() and held.read_text() == name:
        fail(f"{name} is in use")
    volume = folder / "volumes" / name
    for path in volume.iterdir():
        path.unlink()
    volume.rmdir()


def remove_project_volumes(folder: Path, project: str) -> None:
    """What `docker compose down --volumes` does: it keeps a volume that a container holds, and still succeeds."""
    held = folder / "held"
    for volume in sorted((folder / "volumes").iterdir()):
        labels = json.loads((volume / "labels").read_text())
        if labels.get(PROJECT_LABEL) != project:
            continue
        if held.exists() and held.read_text() == volume.name:
            print(f"Volume {volume.name} Resource is still in use")
            continue
        remove_volume(folder, volume.name)


def create_volume(volumes: Path, args: list[str]) -> None:
    name = args[0]
    if (volumes / name).exists():
        return
    (volumes / name).mkdir()
    labels = [arg for arg in args if arg.startswith("com.")]
    (volumes / name / "labels").write_text(
        json.dumps(dict(label.split("=", 1) for label in labels))
    )
    (volumes / name / "content").write_bytes(tar_of(""))


def run_container(folder: Path, args: list[str]) -> None:
    if (folder / "offline").exists():
        fail("no such host")
    mount = option(args, "-v", "")
    if mount is None:
        return
    name = mount.split(":")[0]
    create_volume(folder / "volumes", [name])
    content = folder / "volumes" / name / "content"
    if "-xf" in args:
        content.write_bytes(sys.stdin.buffer.read())
    else:
        sys.stdout.buffer.write(content.read_bytes())


def main(folder: Path, args: list[str]) -> None:
    line = " ".join(args)

    def hit(fault: str) -> bool:
        path = folder / fault
        return path.exists() and path.read_text() in line

    if hit("pause"):
        (folder / "paused").touch()
        while (folder / "pause").exists():
            time.sleep(0.05)
    if hit("hold-on"):
        (folder / "hold-next").rename(folder / "held")
        (folder / "hold-on").unlink()
    if hit("start"):
        (folder / "containers").touch()
    if hit("fail"):
        fail("told to fail")
    match args:
        case ["ps", *_]:
            list_containers(folder, args)
        case ["compose", "--project-name", project, "down", *options]:
            (folder / "containers").unlink(missing_ok=True)
            if "--volumes" in options:
                remove_project_volumes(folder, project)
        case ["volume", "ls", *_]:
            list_volumes(folder / "volumes", args)
        case ["volume", "rm", name]:
            remove_volume(folder, name)
        case ["volume", "create", *_]:
            create_volume(folder / "volumes", args[2:])
        case ["run", *_]:
            run_container(folder, args)
        case _:
            fail(line)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2:])
