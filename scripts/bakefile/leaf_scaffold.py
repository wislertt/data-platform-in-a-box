import tomllib
from pathlib import Path

import typer
from bake import Context, console, spawn_env

from scripts.bakefile.locations import DATA_PLATFORM, REPO

LEAF_PYPROJECT = """\
[project]
name = "{name}"
version = "0.0.0"
description = "{description}"
classifiers = ["Private :: Do Not Upload"]
requires-python = ">={python}"
dependencies = []

[dependency-groups]
dev = [
  "bakefile[lib]>=0.0.156",
  "deptry>=0.24.0",
  "pytest-cov>=7.0.0",
  "pytest>=9.0.2",
  "toml-sort>=0.24.3"
]

[build-system]
requires = ["uv_build>=0.11.0,<0.15"]
build-backend = "uv_build"

[tool.deptry]
# bake tooling, a dev dependency, never imported by the package
extend_exclude = ["bakefile.py"]
known_first_party = ["{package}"]

[tool.deptry.package_module_name_map]
bakefile = ["bake", "bakelib"]

[tool.ruff.lint.isort]
# so root `bake lint` and the leaf's own lint agree on the import groups
known-first-party = ["{package}"]
"""

LEAF_BAKEFILE = '''\
from bakelib import PythonSpace


class {cls}(PythonSpace):
    """{description}"""


bakebook = {cls}()
'''


def new_leaf_files(leaf: Path, description: str, python: str) -> dict[Path, str]:
    """The files of a new Python leaf at `leaf`, relative to it: a package named after the folder, no tests yet."""
    package = leaf.name.replace("-", "_")
    cls = "".join(part.title() for part in package.split("_")) + "Bakebook"
    fields = {
        "name": leaf.name,
        "package": package,
        "description": description,
        "python": python,
        "cls": cls,
    }
    return {
        Path("pyproject.toml"): LEAF_PYPROJECT.format(**fields),
        Path(".python-version"): f"{python}\n",
        Path("bakefile.py"): LEAF_BAKEFILE.format(**fields),
        Path("src") / package / "__init__.py": "",
    }


def leaf_group(leaf: Path) -> str:
    """The folder of `leaf` that the root excludes name: its top-level folder, or the one under `data-platform/`."""
    depth = 2 if leaf.parts[0] == DATA_PLATFORM.name else 1
    return Path(*leaf.parts[:depth]).as_posix()


def root_excludes_missing(root_pyproject: dict, group: str) -> list[str]:
    """The root `pyproject.toml` keys whose exclude list lacks the folder `group`."""
    keys = {
        "tool.ty.src.exclude": root_pyproject["tool"]["ty"]["src"]["exclude"],
        "tool.deptry.extend_exclude": root_pyproject["tool"]["deptry"][
            "extend_exclude"
        ],
    }
    return [key for key, excluded in keys.items() if group not in excluded]


def create_leaf(ctx: Context, path: Path, description: str) -> None:
    leaf = REPO / path
    if path.is_absolute() or leaf.exists():
        console.error(
            f"{path} must be a new folder, relative to the repo root", markup=False
        )
        raise typer.Exit(1)
    python = (REPO / ".python-version").read_text().strip()
    for name, text in new_leaf_files(path, description, python).items():
        (leaf / name).parent.mkdir(parents=True, exist_ok=True)
        (leaf / name).write_text(text)
    ctx.run(["uv", "lock"], cwd=leaf, env=spawn_env(leaf))
    root_pyproject = tomllib.loads((REPO / "pyproject.toml").read_text())
    group = leaf_group(path)
    steps = [
        f'add Path("{path}") to CORE_LEAVES or JOB_LEAVES in bakefile.py',
        "write the leaf's first test under tests/; until then its `bake test` runs nothing",
    ] + [
        f'add "{group}" to {key} in the root pyproject.toml'
        for key in root_excludes_missing(root_pyproject, group)
    ]
    console.echo(f"created {path}; left to do:", highlight=False)
    for step in steps:
        console.echo(f"- {step}", highlight=False)
