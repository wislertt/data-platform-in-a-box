import os
from pathlib import Path

from bake import Bakebook, command
from platform_kit.images import load_images

LEAF = Path(__file__).parent
PIN_FILE = LEAF / "images.yaml"
CACHE = LEAF / ".cache"
# gofmt -l exits 0 on unformatted files, and `gofmt -l .` would walk the module cache
FORMAT_CHECK = (
    "files=$(find . -name .cache -prune -o -name '*.go' -exec gofmt -l {} +)"
    ' && { [ -z "$files" ] || { echo "gofmt needed: $files"; false; }; }'
)


class PaymentsServiceBakebook(Bakebook):
    """The payments simulator, a Go program that plays the business."""

    image_registry: str = ""

    def _go(self, script: str) -> None:
        """Run a shell script in the pinned Go image, in the leaf, with Go's caches in `.cache/`."""
        CACHE.mkdir(exist_ok=True)
        image = load_images(PIN_FILE)[0].ref(self.image_registry)
        # the user's own ids, so the caches stay the user's files
        user = ["--user", f"{os.getuid()}:{os.getgid()}"]
        env = {
            "HOME": "/tmp",
            "GOCACHE": "/src/.cache/build",
            "GOMODCACHE": "/src/.cache/mod",
            "GOTOOLCHAIN": "local",
            "GOFLAGS": "-buildvcs=false",
        }
        self.ctx.run(
            ["docker", "run", "--rm", "--init", *user]
            + ["-v", f"{LEAF}:/src", "-w", "/src"]
            + [arg for name, value in env.items() for arg in ("-e", f"{name}={value}")]
            + [image, "sh", "-c", script]
        )

    @command()
    def lint(self) -> None:
        """Run `go vet` and `gofmt -l` in the pinned Go image."""
        self._go(f"go vet ./... && {FORMAT_CHECK}")

    @command()
    def test(self) -> None:
        """Run the Go tests in the pinned Go image."""
        self._go("go test ./...")


bakebook = PaymentsServiceBakebook()
