"""`up` on a RustFS whose users an earlier run left unfinished, or that someone changed."""

import json

import pytest
from helpers import StoreRun, bake_in_project, store_under_test

from object_store import StoreCompose, store_users
from object_store.buckets import can_log_in
from object_store.compose import StoreToolError

pytestmark = pytest.mark.skipif(
    store_under_test().name != "rustfs", reason="rc speaks to RustFS only"
)

OPEN = {
    "Version": "2012-10-17",
    "Statement": [{"Effect": "Allow", "Action": ["s3:*"], "Resource": ["*"]}],
}

STOP_AFTER_THE_USER = """
rc admin user remove store sa-spark
rc admin policy remove store sa-spark
rc admin user add store sa-spark "$(head -c 24 /dev/urandom | base64)"
"""


@pytest.mark.parametrize(
    ("break_it", "repaired"),
    [
        (
            "rc admin user remove store sa-spark",
            [
                "created user sa-spark",
                "set the login of user sa-spark",
                "attached policy sa-spark to user sa-spark",
            ],
        ),
        (
            STOP_AFTER_THE_USER,
            [
                "set the login of user sa-spark",
                "wrote policy sa-spark",
                "attached policy sa-spark to user sa-spark",
            ],
        ),
        ("rc admin user disable store sa-spark", ["enabled user sa-spark"]),
        (
            "rc admin policy attach store readwrite --user sa-spark",
            ["attached policy sa-spark to user sa-spark"],
        ),
        (
            "cat >/tmp/p.json && rc admin policy create store sa-spark /tmp/p.json",
            ["wrote policy sa-spark"],
        ),
    ],
    ids=[
        "no user",
        "stopped after the user",
        "disabled",
        "other policy",
        "wider policy",
    ],
)
def test_up_repairs_a_user_and_then_reports_nothing(
    store_run: StoreRun, break_it: str, repaired: list[str]
) -> None:
    compose = StoreCompose(store_run.project, store_under_test())
    compose.run_tool(f"set -e\nexec >/dev/null\n{break_it}", stdin=json.dumps(OPEN))
    printed = [
        [line for line in bake_in_project("up").splitlines() if "store: " in line]
        for _ in range(2)
    ]
    assert printed[0] == [f"store: {change}" for change in repaired]
    assert printed[1] == ["store: nothing changed"]
    [spark] = [user for user in store_users("d") if user.name == "sa-spark"]
    assert can_log_in(spark, store_run.s3_address)


def test_a_failed_tool_says_why_and_hides_what_went_in(store_run: StoreRun) -> None:
    compose = StoreCompose(store_run.project, store_under_test())
    with pytest.raises(StoreToolError) as failed:
        compose.run_tool('read -r x; echo "no $x" >&2; exit 3', stdin="hidden-login\n")
    assert "no ***" in str(failed.value)
    assert "hidden-login" not in str(failed.value)
