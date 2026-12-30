import json
import subprocess
from pathlib import Path

import pytest

LEAF = Path(__file__).parents[2]


def parse(target: str, folder: Path) -> dict:
    """The manifest dbt reads from the project for one target, without connecting to it."""
    run = subprocess.run(
        [
            "dbt",
            "parse",
            "--target",
            target,
            "--profiles-dir",
            str(LEAF),
            "--project-dir",
            str(LEAF),
        ]
        + ["--target-path", str(folder / "target"), "--log-path", str(folder / "logs")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    return json.loads((folder / "target" / "manifest.json").read_text())


@pytest.fixture(scope="module")
def manifest(tmp_path_factory: pytest.TempPathFactory) -> dict:
    return parse("fixture", tmp_path_factory.mktemp("parse"))


def missing(node: dict) -> list[str]:
    config = node["config"]
    # a snapshot cannot carry a contract
    wanted = {
        "contract": node["resource_type"] == "snapshot"
        or config["contract"]["enforced"],
        "owner": config["meta"].get("owner"),
        "description": node["description"],
        **{
            f"{name}.description": column["description"]
            for name, column in node["columns"].items()
        },
    }
    return [f"{node['name']}: {what}" for what, value in wanted.items() if not value]


def test_every_table_has_a_contract_an_owner_and_descriptions(manifest: dict) -> None:
    tables = [
        n
        for n in manifest["nodes"].values()
        if n["resource_type"] in ("model", "snapshot")
    ]

    assert tables
    assert [gap for table in tables for gap in missing(table)] == []


def test_a_snapshot_first_drops_the_temporary_table_of_a_failed_run(
    manifest: dict,
) -> None:
    hooks = {
        name: [hook["sql"] for hook in node["config"]["pre-hook"]]
        for name, node in manifest["nodes"].items()
        if node["resource_type"] == "snapshot"
    }

    drop = "drop table if exists {{ make_temp_relation(this) }}"
    assert hooks == {
        "snapshot.payments.dim__card_history": [drop],
        "snapshot.payments.dim__merchant_history": [drop],
    }


def test_the_trino_target_parses_with_no_trino_running(tmp_path: Path) -> None:
    assert parse("trino", tmp_path)["metadata"]["adapter_type"] == "trino"
