"""The whole chain through `bake e2e`, on one platform in a Compose project of its own; needs Docker."""

import shutil
import tempfile
import uuid
from collections.abc import Generator
from pathlib import Path

import pytest

from scripts.bakefile.locations import built_site_dir
from tests.acceptance.checks import Page, links_outside_base, read_page
from tests.acceptance.constants import BASE_PATH, DATES, PAYMENTS_PER_DATE
from tests.acceptance.stack import ECB_FILE
from tests.helpers import run_bake

PROJECT = f"dpbox-test-{uuid.uuid4().hex[:6]}"
AWS_CONFIG = Path(tempfile.mkdtemp(prefix="dpbox-test-aws-")) / "config"


def bake(*args: str) -> None:
    """Run root `bake` in this test's own Compose project and AWS config, required to pass."""
    code, output = run_bake(
        *args,
        env={
            "ENV": "d",
            "COMPOSE_PROJECT_NAME": PROJECT,
            "LOCAL_AWS_CONFIG": str(AWS_CONFIG),
            "ECB_SOURCE": str(ECB_FILE),
        },
    )
    assert code == 0, f"bake {' '.join(args)} failed:\n{output}"


def built_page() -> Page:
    return read_page((built_site_dir(PROJECT) / "index.html").read_text())


def assert_shows(page: Page, days: tuple[str, ...]) -> None:
    assert page.values["last-logical-date"] == days[-1]
    assert page.values["total-payments"] == str(len(days) * PAYMENTS_PER_DATE)
    assert float(page.values["total-amount-eur"]) > 0
    assert {test_id[len("risk-") :].rsplit("-", 1)[0] for test_id in page.risk_rows} == set(days)  # fmt: skip


@pytest.fixture(scope="module")
def project_removed_afterwards() -> Generator[None]:
    try:
        yield
    finally:
        bake("down", "--volumes")
        shutil.rmtree(built_site_dir(PROJECT), ignore_errors=True)
        shutil.rmtree(AWS_CONFIG.parent, ignore_errors=True)


@pytest.mark.usefixtures("project_removed_afterwards")
def test_the_payments_page_grows_with_a_second_logical_date() -> None:
    bake("e2e", "--logical-date", DATES[0])
    assert_shows(built_page(), DATES[:1])

    bake("e2e", "--logical-date", DATES[1])
    page = built_page()
    assert_shows(page, DATES[:2])
    assert links_outside_base(page.links, BASE_PATH) == []
