"""Done check D6: each stage fits the memory limit, as `bake measure` reports it; needs Docker."""

import json
from collections.abc import Generator
from typing import Any

import pytest

from tests.acceptance.checks import memory_breaches
from tests.acceptance.constants import MEMORY_DATE, MEMORY_LIMIT_BYTES, STAGE_SERVICES
from tests.acceptance.stack import throwaway_platform

Measured = dict[str, tuple[int, str, dict[str, Any] | None]]


@pytest.fixture(scope="module")
def measured() -> Generator[Measured]:
    """Each stage's exit code, output and report, measured in run order on one platform."""
    results: Measured = {}
    with throwaway_platform() as stack:
        stack.run("up")
        for stage in STAGE_SERVICES:
            out = stack.folder / f"{stage}.json"
            code, output = stack.bake(
                "measure", stage, "--logical-date", MEMORY_DATE, "--out", str(out)
            )
            report = json.loads(out.read_text()) if out.exists() else None
            results[stage] = code, output, report
        yield results


@pytest.mark.parametrize("stage", STAGE_SERVICES)
def test_the_stage_peaks_under_the_limit(measured: Measured, stage: str) -> None:
    """D6: the stage's peak memory, summed over the project's containers, is under 7,000,000,000 bytes."""
    code, output, report = measured[stage]
    assert report is not None, f"bake measure {stage} wrote no report:\n{output}"

    breaches = memory_breaches(
        report, limit=MEMORY_LIMIT_BYTES, services=STAGE_SERVICES[stage]
    )

    assert breaches == [], report
    assert code == 0, output
    assert report["stage"] == stage
    assert report["logical_date"] == MEMORY_DATE
    assert report["budget_bytes"] == MEMORY_LIMIT_BYTES
    assert report["duration_seconds"] > 0
