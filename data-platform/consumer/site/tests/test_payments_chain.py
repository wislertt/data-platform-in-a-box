"""The leaf's commands against the real core and Trino; needs Docker. The tests run in file order on one project."""

import configparser
import re
import shutil
import subprocess
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import boto3
import pytest
from bake import spawn_env
from object_store import IN_NETWORK_S3_ENDPOINT
from object_store.users import store_secret
from platform_kit.compose import project_network
from platform_kit.naming import Bucket, bucket_name, load_platform_config

LEAF = Path(__file__).parent.parent
REPO = LEAF.parents[2]
TRINO_LEAF = REPO / "data-platform" / "undercurrents" / "platform" / "trino"
EXP_BUCKET = bucket_name("d", Bucket("exp", "site"), load_platform_config())
BASE = "/prefix/d/"
EXPORT = "exp__payment_daily.parquet"
RISKS = ("low", "medium", "high")
DAYS = 10_000

CREATE = """create table mart.payment_daily (
    payment_date date, risk_category varchar, payment_count bigint, approved_count bigint,
    declined_count bigint, amount_eur decimal(18,2), approved_amount_eur decimal(18,2),
    _logical_date date, _loaded_at timestamp(6) with time zone, _source varchar)"""
# enough rows that Trino answers in more than one page
INSERT = f"""insert into mart.payment_daily
    select d, risk, 2, 1, 1, cast(i as decimal(18,2)) + decimal '0.07', decimal '0.00',
        d, current_timestamp(6), 'test'
    from (select i, date_add('day', i, date '2000-01-01') as d
          from unnest(sequence(0, {DAYS - 1})) as days(i))
    cross join unnest(array['low', 'medium', 'high']) as risks(risk)"""


@dataclass(frozen=True)
class Stack:
    """A Compose project of the test's own, with the core up."""

    project: str
    folder: Path
    settings: dict[str, str]

    def bake(self, *args: str, cwd: Path = LEAF) -> tuple[int, str]:
        env = spawn_env(cwd, prepend_venv=True) | self.settings
        result = subprocess.run(
            ["bake", *args],
            cwd=cwd,
            # a None value means unset
            env={name: value for name, value in env.items() if value is not None},
            capture_output=True,
            text=True,
            check=False,
        )
        printed = result.stdout + result.stderr
        for name in ("sa-site", "sa-trino", "sa-dbt"):
            assert store_secret(name) not in printed
        return result.returncode, printed

    def bake_ok(self, *args: str, cwd: Path = LEAF) -> str:
        code, printed = self.bake(*args, cwd=cwd)
        assert code == 0, printed
        return printed

    def sql(self, statement: str) -> None:
        """Run `statement` through the trino leaf as `sa-dbt`."""
        out = str(self.folder / "out.json")
        self.bake_ok("query", "trino", "--sql", statement, "--out", out, cwd=REPO)

    def export(self) -> tuple[int, str]:
        """The leaf's `export` while Trino runs as `sa-trino`."""
        self.bake_ok("up", "--principal", "sa-trino", cwd=TRINO_LEAF)
        try:
            return self.bake("export", "--trino-url", "http://trino:8080", *self.location())  # fmt: skip
        finally:
            self.bake_ok("down", cwd=TRINO_LEAF)

    def location(self) -> list[str]:
        return [
            *["--exp-bucket", EXP_BUCKET, "--s3-endpoint", IN_NETWORK_S3_ENDPOINT],
            *["--network", project_network(self.project)],
        ]

    def build(self) -> tuple[Path, str]:
        """Build the site and give its folder and the payments page."""
        out = LEAF / "build" / self.project
        self.bake_ok("build", *self.location(), "--out", str(out))
        return out, (out / "index.html").read_text()

    def exp_bucket(self) -> Any:
        """The exp bucket, reached from the host with the store's `sa-site` keys."""
        config = configparser.ConfigParser()
        config.read(self.settings["AWS_CONFIG_FILE"])
        profile = config["profile sa-site"]
        return boto3.resource(
            "s3",
            endpoint_url=profile["endpoint_url"],
            aws_access_key_id=profile["aws_access_key_id"],
            aws_secret_access_key=profile["aws_secret_access_key"],
            region_name=profile["region"],
        ).Bucket(EXP_BUCKET)

    def exported(self) -> dict[str, str]:
        """Each object in the exp bucket, by its key, with its ETag."""
        return {item.key: item.e_tag for item in self.exp_bucket().objects.all()}


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    project = f"dpbox-test-{uuid.uuid4().hex[:6]}"
    folder = tmp_path_factory.mktemp("payments")
    aws_config = str(folder / "aws" / "config")
    settings = {
        "ENV": "d",
        "COMPOSE_PROJECT_NAME": project,
        "LOCAL_AWS_CONFIG": aws_config,
        "AWS_CONFIG_FILE": aws_config,
        "AWS_SHARED_CREDENTIALS_FILE": aws_config,
        "SITE_BASE_PREFIX": "/prefix/",
    }
    stack = Stack(project, folder, settings)
    try:
        stack.bake_ok("up", cwd=REPO)
        yield stack
    finally:
        # also removes a Trino a failed test left
        stack.bake_ok("down", "--volumes", cwd=REPO)
        shutil.rmtree(LEAF / "build" / project, ignore_errors=True)


def test_an_empty_mart_exits_1_with_a_clear_message_and_writes_nothing(
    stack: Stack,
) -> None:
    stack.sql(CREATE)

    code, printed = stack.export()

    assert code == 1, printed
    assert "mart.payment_daily is empty" in printed
    assert stack.exported() == {}


def test_a_missing_export_fails_the_build_and_names_it(stack: Stack) -> None:
    code, printed = stack.bake(
        "build", *stack.location(), "--out", str(LEAF / "build" / stack.project)
    )

    assert code != 0
    assert "no export at" in printed
    assert EXPORT in printed


def test_the_page_equals_the_inserted_rows_to_the_cent_over_many_trino_pages(
    stack: Stack,
) -> None:
    stack.sql(INSERT)

    code, printed = stack.export()

    assert code == 0, printed
    exported = re.search(r"exported (\d+) rows .*?in (\d+) result pages", printed)
    assert exported, printed
    assert int(exported[1]) == DAYS * len(RISKS)
    assert int(exported[2]) > 1
    assert list(stack.exported()) == [EXPORT]

    out, page = stack.build()
    expected = {
        (str(date(2000, 1, 1) + timedelta(i)), risk): ("2", str(i + Decimal("0.07")))
        for i in range(DAYS)
        for risk in RISKS
    }
    shown = re.findall(
        r'data-testid="risk-(\d{4}-\d\d-\d\d)-(\w+)" data-payment-count="([^"]*)" data-amount-eur="([^"]*)"',
        page,
    )
    assert len(shown) == len(expected)
    assert {(day, risk): (count, amount) for day, risk, count, amount in shown} == expected  # fmt: skip
    total = sum(Decimal(amount) for _, amount in expected.values())
    for testid, value in (
        ("last-logical-date", max(day for day, _ in expected)),
        ("total-payments", str(2 * len(expected))),
        ("total-amount-eur", str(total)),
    ):
        assert f'data-testid="{testid}">{value}<' in page
    assert "synthetic" in page
    assert "ECB reference rates, for information only" in page
    links = [
        link
        for html in out.rglob("*.html")
        for link in re.findall(r'(?:href|src)="(/[^"]*)"', html.read_text())
    ]
    assert links
    assert all(link.startswith(BASE) for link in links), links
