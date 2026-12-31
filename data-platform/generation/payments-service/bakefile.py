import os
import sys
from pathlib import Path
from typing import Annotated

import typer
from bake import command
from bakelib import EnvBakebook, EnvBakebooks, GcpLandingZoneEnv
from platform_kit.compose import Compose, current_project, env_code
from platform_kit.images import env_file, load_images, write_env

LEAF = Path(__file__).parent
PIN_FILE = LEAF / "images.yaml"
COMPOSE_FILE = LEAF / "compose.yaml"
SERVICE = "payments-simulator"
CACHE = LEAF / ".cache"
# the fixed throwaway password of the local login, as the Postgres leaf creates it
PAYMENTS_DSN = "postgres://sa_payments:sa_payments-local-secret@postgres:5432/payments?sslmode=disable"
# built aside and moved into place, so a run that is using the binary keeps a whole one
BUILD = (
    "mkdir -p .cache/bin && aside=$(mktemp -d .cache/aside.XXXXXX)"
    ' && CGO_ENABLED=0 go build -trimpath -o "$aside/bin" ./cmd/payments-simulator'
    ' && mv -f "$aside/bin" .cache/bin/payments-simulator && rmdir "$aside"'
)
# gofmt -l exits 0 on unformatted files, and `gofmt -l .` would walk the module cache
FORMAT_CHECK = (
    "files=$(find . -name .cache -prune -o -name '*.go' -exec gofmt -l {} +)"
    ' && { [ -z "$files" ] || { echo "gofmt needed: $files"; false; }; }'
)


class BasePaymentsServiceBakebook(EnvBakebook[GcpLandingZoneEnv]):
    """The payments simulator, a Go program that plays the business."""

    image_registry: str = ""
    compose_project_name: str = ""

    def _go(self, script: str, labels: tuple[str, ...] = ()) -> None:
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
            ["docker", "run", "--rm", "--init", *user, *labels]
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
        """Run the Go tests in the pinned Go image, then `tests/` against a Postgres of their own."""
        self._go("go test ./...")
        self.ctx.run([sys.executable, "-m", "pytest", str(LEAF / "tests")])

    @command()
    def simulate(
        self,
        logical_date: Annotated[
            str, typer.Option(help="The logical date to simulate, as YYYY-MM-DD")
        ],
        seed: Annotated[int, typer.Option(help="The seed of the day's rows")],
    ) -> None:
        """Build the simulator and write one logical date into database `payments`; needs Postgres up."""
        self._simulator("--logical-date", logical_date, "--seed", str(seed))

    @command()
    def finish_day(
        self,
        logical_date: Annotated[
            str, typer.Option(help="The simulated date to finish, as YYYY-MM-DD")
        ],
    ) -> None:
        """Mark a simulated date as finished, so `simulate` takes the next one; needs Postgres up.

        It is the last step of a date's chain. It does not check `raw` or the tables dbt builds,
        so it is no way round a failed date: run that date again instead.
        """
        self._simulator("finish-day", "--logical-date", logical_date)

    def _simulator(self, *args: str) -> None:
        """Build the simulator and run it on the project's network."""
        project = current_project(env_code(self.env), LEAF, self.compose_project_name)
        # the labels `bake measure` finds the stack's containers by
        labels = (
            *("--label", f"com.docker.compose.project={project}"),
            *("--label", "com.docker.compose.service=payments-build"),
            *("--label", "com.docker.compose.oneoff=True"),
        )
        self._go(BUILD, labels)
        write_env(PIN_FILE, self.image_registry)
        compose = Compose(project, COMPOSE_FILE, env_file(PIN_FILE))
        result = self.ctx.run(
            compose.command("run", "--rm", "--no-deps", "-T", SERVICE) + list(args),
            # by environment, so the password is in no process's arguments
            env={**os.environ, "PAYMENTS_DSN": PAYMENTS_DSN},
            check=False,
        )
        # the simulator has said why, so no traceback
        if result.returncode != 0:
            raise typer.Exit(result.returncode)


class PaymentsServiceD(BasePaymentsServiceBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("d")


class PaymentsServiceN(BasePaymentsServiceBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("n")


class PaymentsServiceP(BasePaymentsServiceBakebook):
    env: GcpLandingZoneEnv = GcpLandingZoneEnv("p")


class PaymentsServiceLeaf(EnvBakebooks[BasePaymentsServiceBakebook]):
    d: BasePaymentsServiceBakebook = PaymentsServiceD()
    n: BasePaymentsServiceBakebook = PaymentsServiceN()
    p: BasePaymentsServiceBakebook = PaymentsServiceP()


bakebook = PaymentsServiceLeaf.get()
