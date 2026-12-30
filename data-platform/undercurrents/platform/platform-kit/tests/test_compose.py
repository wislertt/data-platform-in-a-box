from pathlib import Path

from platform_kit.compose import Compose


def test_the_compose_command_names_the_project_the_env_file_and_the_compose_file() -> (
    None
):
    compose = Compose("dpbox-d-ab12", Path("/leaf/compose.yaml"), Path("/leaf/.env"))

    assert compose.up_command("postgres") == [
        "docker",
        "compose",
        "--project-name",
        "dpbox-d-ab12",
        "--env-file",
        "/leaf/.env",
        "--file",
        "/leaf/compose.yaml",
        "up",
        "--detach",
        "--wait",
        "postgres",
    ]
    assert compose.down_command(volumes=True)[-2:] == ["down", "--volumes"]
