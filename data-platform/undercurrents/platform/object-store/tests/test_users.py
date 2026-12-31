import configparser
import json
from pathlib import Path
from typing import Any

import botocore.session
import pytest
from helpers import store_under_test
from platform_kit.naming import StorePrincipal, load_platform_config

from object_store import store_users
from object_store.aws_config import write_aws_config
from object_store.users import policy

ADDRESS = "127.0.0.1:9000"


def actions_on(document: dict[str, Any], resource: str) -> set[str]:
    return {
        action
        for statement in document["Statement"]
        if resource in statement["Resource"]
        for action in statement["Action"]
    }


def test_each_store_principal_of_the_platform_is_a_store_user() -> None:
    names = [user.name for user in store_users("d")]
    assert names == ["sa-polaris", "sa-spark", "sa-site"]


def test_a_users_secret_is_not_in_its_repr() -> None:
    for user in store_users("d"):
        assert user.secret not in repr(user)


def test_keys_under_a_prefix_are_written_and_listed_only_there() -> None:
    [_, spark, _] = store_users("d")
    assert actions_on(spark.policy, "arn:aws:s3:::bkt-d-pay-raw-k3f9/ecb/*") == {
        "s3:GetObject",
        "s3:PutObject",
    }
    [listing] = [s for s in spark.policy["Statement"] if "s3:ListBucket" in s["Action"]]
    assert listing["Condition"] == {"StringLike": {"s3:prefix": ["ecb/*"]}}
    assert "arn:aws:s3:::bkt-d-pay-raw-k3f9/*" not in json.dumps(spark.policy)


def test_only_the_vending_user_may_assume_a_role() -> None:
    effects = {
        user.name: [
            statement["Effect"]
            for statement in user.policy["Statement"]
            if "sts:AssumeRole" in statement["Action"]
        ]
        for user in store_users("d")
    }
    assert effects == {
        "sa-polaris": ["Allow"],
        "sa-spark": ["Deny"],
        "sa-site": ["Deny"],
    }


def test_a_policy_names_the_buckets_of_its_env() -> None:
    for user in store_users("n"):
        assert "bkt-n-pay-" in json.dumps(user.policy)
        assert "bkt-d-" not in json.dumps(user.policy)


def test_a_bucket_granted_whole_has_no_prefix_condition() -> None:
    principal = StorePrincipal("sa-x", write=("exp-site",))
    document = policy(principal, "d", load_platform_config())
    assert "Condition" not in json.dumps(document)


@pytest.mark.parametrize("name", ["default", "sa-spark", "sa-site"])
def test_each_profile_reads_as_a_config_and_as_a_credentials_file(
    tmp_path: Path, name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = store_under_test()
    path = tmp_path / "config"
    write_aws_config(path, store, ADDRESS, store_users("d"))
    logins = {user.name: (user.name, user.secret) for user in store_users("d")}
    logins["default"] = (store.root_user, store.root_secret)
    none = str(tmp_path / "none")
    for config, credentials in ((path, none), (none, path), (path, path)):
        monkeypatch.setenv("AWS_CONFIG_FILE", str(config))
        monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(credentials))
        session = botocore.session.Session(profile=name)
        found = session.get_credentials()
        assert (found.access_key, found.secret_key) == logins[name]
        if config == path:
            scoped = session.get_scoped_config()
            assert scoped["endpoint_url"] == f"http://{ADDRESS}"
            assert scoped["s3"] == {"addressing_style": "path"}


def test_only_its_owner_may_read_the_config(tmp_path: Path) -> None:
    path = tmp_path / "config"
    path.touch(mode=0o644)
    for _ in range(2):
        write_aws_config(path, store_under_test(), ADDRESS, store_users("d"))
        assert path.stat().st_mode & 0o777 == 0o600
        path.unlink()


def test_the_user_that_vends_has_no_profile(tmp_path: Path) -> None:
    path = tmp_path / "config"
    write_aws_config(path, store_under_test(), ADDRESS, store_users("d"))
    parser = configparser.ConfigParser()
    parser.read(path)
    assert parser.sections() == [
        "default",
        "profile sa-spark",
        "sa-spark",
        "profile sa-site",
        "sa-site",
    ]
