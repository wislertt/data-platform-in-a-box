import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from object_store.store import RunTool
from object_store.users import StoreUser

# rc exits 5 for a policy the store does not have
READ = """
set -e
rc admin user list store --json
for name in "$@"; do
    rc admin policy info store "$name" --json 2>/tmp/said || {
        code=$?
        [ "$code" -eq 5 ] || { cat /tmp/said >&2; exit "$code"; }
    }
done
"""
# rc takes a new user's secret only as an argument and prints it, so this one is random and replaced
ADD_USER = """
rc admin user add store "$1" "$(head -c 24 /dev/urandom | base64)" >/dev/null
"""
ENABLE_USER = """
rc admin user enable store "$1"
"""
SET_SECRET = """
read -r STORE_USER_SECRET
export STORE_USER_SECRET
rc admin user passwd store "$1" --password-from-env STORE_USER_SECRET
"""
WRITE_POLICY = """
cat >/tmp/policy.json
rc admin policy create store "$1" /tmp/policy.json
"""
# replaces every policy the user has
ATTACH_POLICY = """
rc admin policy attach store "$1" --user "$1"
"""


class RustFS:
    name = "rustfs"
    compose_file = Path(__file__).parent / "compose.yaml"
    # the root keys of a throwaway local store, never a secret
    root_user = "rustfsadmin"
    root_secret = "rustfsadmin"
    console_path = "/rustfs/console/"

    def set_up_users(
        self,
        users: list[StoreUser],
        run_tool: RunTool,
        can_log_in: Callable[[StoreUser], bool],
    ) -> list[str]:
        """Each user holds one policy, which has the user's name."""
        listed, *found = _documents(run_tool(READ, *(user.name for user in users)))
        attached = {user["accessKey"]: user["policies"] for user in listed["users"]}
        disabled = {
            user["accessKey"] for user in listed["users"] if user["status"] != "enabled"
        }
        policies = {info["name"]: info["policy"]["policy"] for info in found}
        changes = []
        for user in users:
            if user.name not in attached:
                run_tool(ADD_USER, user.name)
                changes.append(f"created user {user.name}")
            if user.name in disabled:
                run_tool(ENABLE_USER, user.name)
                changes.append(f"enabled user {user.name}")
            if user.name not in attached or not can_log_in(user):
                run_tool(SET_SECRET, user.name, stdin=f"{user.secret}\n")
                changes.append(f"set the login of user {user.name}")
            if _comparable(policies.get(user.name)) != _comparable(user.policy):
                run_tool(WRITE_POLICY, user.name, stdin=json.dumps(user.policy))
                changes.append(f"wrote policy {user.name}")
            if attached.get(user.name) != [user.name]:
                run_tool(ATTACH_POLICY, user.name)
                changes.append(f"attached policy {user.name} to user {user.name}")
        return changes


def _documents(printed: str) -> list[Any]:
    """Each of the JSON documents in `printed`, which follow each other."""
    decoder, documents = json.JSONDecoder(), []
    while printed := printed.lstrip():
        document, end = decoder.raw_decode(printed)
        documents.append(document)
        printed = printed[end:]
    return documents


def _comparable(policy: Any) -> Any:
    """`policy` in one form: RustFS prints a one-item condition as a plain string, and may reorder lists."""
    if isinstance(policy, dict):
        return {key: _comparable(value) for key, value in policy.items()}
    if isinstance(policy, list) and policy and isinstance(policy[0], dict):
        return [_comparable(statement) for statement in policy]
    if isinstance(policy, list):
        return sorted(policy)
    return [policy] if isinstance(policy, str) else policy


STORE = RustFS()
