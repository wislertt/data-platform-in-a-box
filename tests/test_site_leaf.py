"""The site leaf's commands, run as the root runs them, before they reach Docker."""

import os
from pathlib import Path

import pytest

from tests.helpers import REPO, loaded_bakebook, run_bake

SITE_BAKEFILE = REPO / "data-platform" / "consumer" / "site" / "bakefile.py"


ONLY_DEFAULT_KEYS = (
    "[default]\naws_access_key_id = a\naws_secret_access_key = b\nregion = r\n"
)
SITE_KEYS = ONLY_DEFAULT_KEYS.replace("[default]", "[profile sa-site]")
LOCATION = ["--exp-bucket", "exp", "--s3-endpoint", "http://x", "--network", "none"]


def site_command(command: str, out: Path) -> list[str]:
    """A dry run of the site leaf's `export` or `build`."""
    own = {"export": ["--trino-url", "http://t"], "build": ["--out", str(out)]}
    return [
        "-C",
        "data-platform/consumer/site",
        "-n",
        command,
        *own[command],
        *LOCATION,
    ]


def test_export_without_aws_config_file_fails_and_names_it(tmp_path: Path) -> None:
    (tmp_path / ".aws").mkdir()
    (tmp_path / ".aws" / "config").write_text(SITE_KEYS)
    code, output = run_bake(
        *site_command("export", tmp_path / "out"),
        env={"HOME": str(tmp_path)},
        unset=("AWS_CONFIG_FILE",),
    )
    assert code != 0
    assert "AWS_CONFIG_FILE" in output


@pytest.mark.parametrize("command", ["export", "build"])
def test_the_commands_that_reach_the_store_take_only_the_sa_site_keys(
    tmp_path: Path, command: str
) -> None:
    aws_config = tmp_path / "config"
    aws_config.write_text(ONLY_DEFAULT_KEYS)
    code, output = run_bake(
        *site_command(command, tmp_path / "out"),
        env={"AWS_CONFIG_FILE": str(aws_config)},
    )
    assert code == 1, output
    assert "profile sa-site" in output


@pytest.mark.parametrize(
    ("env", "code", "folder"),
    [(None, "d", "d"), ("d", "d", "d"), ("n", "n", "n"), ("p", "p", "")],
)
def test_each_env_picks_its_own_bakebook_and_site_folder(
    monkeypatch: pytest.MonkeyPatch, env: str | None, code: str, folder: str
) -> None:
    bakebook = loaded_bakebook(monkeypatch, SITE_BAKEFILE, env)
    assert (str(bakebook.env), bakebook.site_folder) == (code, folder)


@pytest.mark.parametrize("env", ["x", "s"])
def test_an_unknown_env_is_refused_at_load_naming_d_n_and_p(env: str) -> None:
    code, output = run_bake(
        "-C", "data-platform/consumer/site", "-n", "lint", env={"ENV": env}
    )
    assert code != 0
    assert "Available envs: ['d', 'n', 'p']" in output, output


@pytest.mark.parametrize(
    ("env", "base"), [("p", "/prefix/"), ("n", "/prefix/n/"), ("d", "/prefix/d/")]
)
def test_build_hands_astro_site_base_prefix_plus_the_env_folder(
    tmp_path: Path, env: str, base: str
) -> None:
    aws_config = tmp_path / "config"
    aws_config.write_text(SITE_KEYS)
    code, output = run_bake(
        *site_command("build", tmp_path / "out"),
        env={
            "ENV": env,
            "SITE_BASE_PREFIX": "/prefix/",
            "AWS_CONFIG_FILE": str(aws_config),
        },
    )
    assert code == 0, output
    assert f"npm run build -- --base {base} " in output, output


@pytest.mark.parametrize("command", ["export", "build"])
def test_a_node_job_on_the_stacks_network_carries_the_compose_labels(
    tmp_path: Path, command: str
) -> None:
    aws_config = tmp_path / "config"
    aws_config.write_text(SITE_KEYS)
    code, output = run_bake(
        *site_command(command, tmp_path / "out"),
        env={"AWS_CONFIG_FILE": str(aws_config), "COMPOSE_PROJECT_NAME": "mine"},
    )
    assert code == 0, output
    assert "--label com.docker.compose.project=mine " in output, output
    assert "--label com.docker.compose.service=site " in output, output
    assert "--label com.docker.compose.oneoff=True " in output, output


def test_build_removes_what_an_earlier_build_left_in_out(tmp_path: Path) -> None:
    aws_config = tmp_path / "config"
    aws_config.write_text(SITE_KEYS)
    out = tmp_path / "out"
    out.mkdir()
    (out / "stale.html").write_text("old")
    docker = tmp_path / "bin" / "docker"
    docker.parent.mkdir()
    docker.write_text("#!/bin/sh\n")
    docker.chmod(0o755)
    command = [word for word in site_command("build", out) if word != "-n"]

    code, output = run_bake(
        *command,
        env={
            "AWS_CONFIG_FILE": str(aws_config),
            "PATH": f"{docker.parent}{os.pathsep}{os.environ['PATH']}",
        },
    )

    assert code == 0, output
    assert not (out / "stale.html").exists()
