"""What the root is made of: the bakebook `ENV` picks, and the core `bake up` starts."""

import re

import pytest

from tests.helpers import REPO, loaded_bakebook, run_bake


def test_without_env_the_root_runs_as_d() -> None:
    code, output = run_bake("-n", "down", unset=("ENV",))
    assert code == 0, output
    assert "dpbox-d-" in output


def test_env_n_runs_the_root_as_n() -> None:
    code, output = run_bake("-n", "down", env={"ENV": "n"})
    assert code == 0, output
    assert "dpbox-n-" in output


@pytest.mark.parametrize("env", ["x", "s"])
def test_an_unknown_env_is_refused_at_load_naming_d_n_and_p(env: str) -> None:
    code, output = run_bake("-n", "down", env={"ENV": env})
    assert code != 0
    assert "Available envs: ['d', 'n', 'p']" in output, output


@pytest.mark.parametrize(
    ("env", "folder"), [(None, "d"), ("d", "d"), ("n", "n"), ("p", "")]
)
def test_each_env_has_its_own_site_folder(
    monkeypatch: pytest.MonkeyPatch, env: str | None, folder: str
) -> None:
    assert loaded_bakebook(monkeypatch, REPO / "bakefile.py", env).site_folder == folder


def test_up_starts_the_object_store_then_postgres_then_polaris() -> None:
    code, output = run_bake("-n", "up")

    assert code == 0, output
    started = re.findall(r"bake -C \S*/platform/(\S+) up", output)
    assert started == ["object-store", "postgres", "polaris"]


@pytest.mark.parametrize("env", ["d", "n", "p"])
def test_each_env_has_the_default_settings_of_the_new_commands(
    monkeypatch: pytest.MonkeyPatch, env: str
) -> None:
    for name in ("SIMULATOR_SEED", "ECB_SOURCE", "STATE_BACKEND", "STATE_DIR"):
        monkeypatch.delenv(name, raising=False)

    bakebook = loaded_bakebook(monkeypatch, REPO / "bakefile.py", env)

    assert (bakebook.simulator_seed, bakebook.ecb_source) == (42, "")
    assert bakebook.state_backend == "local"
    assert bakebook.state_folder(env) == REPO / ".state" / env
