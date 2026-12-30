import tomllib
from pathlib import Path

from scripts.bakefile.leaf_scaffold import (
    leaf_group,
    new_leaf_files,
    root_excludes_missing,
)
from tests.helpers import REPO, run_bake


def test_a_new_leaf_names_its_package_and_bakebook_after_the_folder() -> None:
    files = new_leaf_files(
        Path("data-platform/producer/2-x/fx-rates"), "Lands FX rates.", "3.15"
    )

    assert set(files) == {
        Path("pyproject.toml"),
        Path(".python-version"),
        Path("bakefile.py"),
        Path("src/fx_rates/__init__.py"),
    }
    pyproject = tomllib.loads(files[Path("pyproject.toml")])
    assert pyproject["project"]["name"] == "fx-rates"
    assert pyproject["project"]["requires-python"] == ">=3.15"
    assert pyproject["tool"]["deptry"]["known_first_party"] == ["fx_rates"]
    assert pyproject["tool"]["ruff"]["lint"]["isort"]["known-first-party"] == [
        "fx_rates"
    ]
    assert "class FxRatesBakebook(PythonSpace):" in files[Path("bakefile.py")]


def test_root_excludes_missing_names_only_the_lists_without_the_group() -> None:
    root = tomllib.loads((REPO / "pyproject.toml").read_text())

    producer = leaf_group(Path("data-platform/producer/2-x/fx-rates"))
    generation = leaf_group(Path("data-platform/generation/payments"))

    assert root_excludes_missing(root, producer) == []
    assert generation == "data-platform/generation"
    assert leaf_group(Path("tools/x")) == "tools"
    assert root_excludes_missing(root, generation) == [
        "tool.ty.src.exclude",
        "tool.deptry.extend_exclude",
    ]


def test_leaf_new_refuses_a_folder_that_exists() -> None:
    code, output = run_bake(
        "leaf",
        "new",
        "data-platform/producer/1-ingestion/batch-ingest",
        "--description",
        "x",
    )

    assert code == 1
    assert "must be a new folder" in output
