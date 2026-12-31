from helpers import bake_ok, new_project


def test_a_dry_run_of_up_sets_nothing_up() -> None:
    assert "postgres: " not in bake_ok("-n", "up", project=new_project())
