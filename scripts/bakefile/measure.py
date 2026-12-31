"""The peak memory of a workload: sample every container of a Compose project while it runs."""

import re
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise
from typing import Protocol

# a `docker stats` sample takes about 2 s by itself; this only keeps an empty project from spinning
INTERVAL_SECONDS = 0.1
# a container that exits between `docker ps` and `docker stats` fails the whole stats call
STATS_ATTEMPTS = 3
# a hung call must not blind the sampler for long; a healthy `docker stats` takes about 2 s
DOCKER_TIMEOUT_SECONDS = 8
# above one timed-out call plus a normal sample, so one hang on a busy computer passes and two in a row do not
MAX_GAP_SECONDS = 15.0
UNITS = {
    "B": 1,
    "kB": 1000,
    "KB": 1000,
    "MB": 1000**2,
    "GB": 1000**3,
    "KiB": 1024,
    "MiB": 1024**2,
    "GiB": 1024**3,
    "TiB": 1024**4,
}
SIZE = re.compile(r"([0-9.]+)\s*([A-Za-z]+)")


class SamplingError(RuntimeError):
    """The samples cannot vouch for a peak."""


class DockerError(RuntimeError):
    """A `docker` command failed; the message holds its stderr."""


class Probe(Protocol):
    def memory(self) -> dict[str, int]:
        """Memory in bytes of each running container's service, at one instant."""
        ...


@dataclass(frozen=True)
class Peaks:
    # the highest each service reached, each at its own instant
    containers: dict[str, int]
    # the highest sum over services at one sample
    total_peak_bytes: int
    duration_seconds: float
    # the longest the workload ran with no good sample, from its start to its end
    longest_gap_seconds: float
    # why each sample that could not be taken failed
    missed: list[Exception]


@dataclass(frozen=True)
class DockerProbe:
    """Reads a Compose project's containers from `docker stats`, by Compose service."""

    project: str
    executable: str = "docker"

    def memory(self) -> dict[str, int]:
        attempt = 1
        while True:
            services = dict(
                line.split("\t")
                for line in self._docker(
                    "ps",
                    "--filter",
                    f"label=com.docker.compose.project={self.project}",
                    "--format",
                    '{{.ID}}\t{{.Label "com.docker.compose.service"}}',
                ).splitlines()
            )
            if not services:
                return {}
            try:
                stats = self._docker(
                    "stats",
                    "--no-stream",
                    "--format",
                    "{{.ID}}\t{{.MemUsage}}",
                    *services,
                )
            except DockerError:
                if attempt == STATS_ATTEMPTS:
                    raise
                attempt += 1
                continue
            memory: dict[str, int] = {}
            for line in stats.splitlines():
                container, usage = line.split("\t")
                used = usage.split("/")[0].strip()
                # a container that is just starting or stopping has no number
                if used != "--":
                    service = services[container]
                    memory[service] = memory.get(service, 0) + _bytes(used)
            return memory

    def _docker(self, *args: str) -> str:
        result = subprocess.run(
            [self.executable, *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=DOCKER_TIMEOUT_SECONDS,
        )
        if result.returncode:
            raise DockerError(
                f"docker {args[0]} exited {result.returncode}: {result.stderr.strip()}"
            )
        return result.stdout


def _bytes(size: str) -> int:
    match = SIZE.fullmatch(size)
    if match is None:
        raise ValueError(f"unknown size {size!r}")
    return round(float(match.group(1)) * UNITS[match.group(2)])


def measure(
    workload: Callable[[], object],
    probe: Probe,
    *,
    interval: float = INTERVAL_SECONDS,
    clock: Callable[[], float] = time.monotonic,
) -> Peaks:
    """Run `workload` while sampling `probe`; what `workload` raises comes out unchanged, with the sampler stopped. Raise `SamplingError` when the workload ran more than `MAX_GAP_SECONDS` with no good sample."""
    samples: list[dict[str, int]] = []
    missed: list[Exception] = []
    good_at: list[float] = []
    done = threading.Event()

    def take_sample() -> None:
        try:
            samples.append(probe.memory())
        except Exception as error:  # noqa: BLE001
            missed.append(error)

    def sample() -> None:
        while True:
            failed = len(missed)
            take_sample()
            if len(missed) == failed:
                good_at.append(clock())
            if done.wait(interval):
                return

    sampler = threading.Thread(target=sample, daemon=True)
    begin = clock()
    sampler.start()
    try:
        workload()
        end = clock()
    finally:
        done.set()
        sampler.join()
    # what the workload leaves running counts too
    take_sample()

    # a sample that returned after the workload ended covers it up to its end
    covered = [begin, *(min(at, end) for at in good_at), end]
    longest_gap = max(later - earlier for earlier, later in pairwise(covered))
    if longest_gap > MAX_GAP_SECONDS:
        why = f"; the last failure: {missed[-1]}" if missed else ""
        raise SamplingError(
            f"no good memory sample for {longest_gap:.1f} s, more than {MAX_GAP_SECONDS:.0f} s,"
            f" so the peak could be far too low{why}"
        )

    containers: dict[str, int] = {}
    for snapshot in samples:
        for service, used in snapshot.items():
            containers[service] = max(containers.get(service, 0), used)
    return Peaks(
        containers=dict(sorted(containers.items())),
        total_peak_bytes=max((sum(x.values()) for x in samples), default=0),
        duration_seconds=round(end - begin, 1),
        longest_gap_seconds=round(longest_gap, 1),
        missed=missed,
    )
