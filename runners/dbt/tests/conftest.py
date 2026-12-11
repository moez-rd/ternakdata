import socket
import subprocess
from pathlib import Path
from typing import Any

import pytest

GIT_TOKEN = "git-t0ken"
CLIENT_SECRET = "client-s3cret"


def make_spec(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "transformation": "transformation_01a24b26",
        "code": {
            "kind": "git",
            "url": "https://git.example.com/analytics.git",
            "ref": "main",
            "token": GIT_TOKEN,
        },
        "project_dir": "dbt",
        "spark": {
            "remote": "sc://127.0.0.1:15002",
            "catalogs": [
                {
                    "name": "lab",
                    "uri": "http://lakekeeper:8181/catalog",
                    "warehouse": "01a24a9e-6ded-7529-9ec5-3b32d7c58cf1/lab",
                    "auth": {
                        "token_url": "http://keycloak:8080/realms/ternakdata/protocol/openid-connect/token",
                        "client_id": "ternakdata",
                        "client_secret": CLIENT_SECRET,
                    },
                },
                {
                    "name": "prod",
                    "uri": "http://lakekeeper:8181/catalog",
                    "warehouse": "01a24a9e-6ded-7529-9ec5-3b32d7c58cf1/prod",
                },
            ],
            "default_catalog": "lab",
            "default_namespace": "analytics",
        },
    }
    data.update(changes)
    return data


@pytest.fixture
def spec() -> dict[str, Any]:
    return make_spec()


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    """A repository with a dbt project in folder dbt, on branch main and tag v1."""
    repo = tmp_path / "origin"
    (repo / "dbt").mkdir(parents=True)
    (repo / "dbt" / "dbt_project.yml").write_text("name: shop\n", encoding="utf-8")
    for args in (
        ["init", "--quiet", "--initial-branch", "main"],
        ["add", "."],
        ["commit", "--quiet", "-m", "first"],
        ["tag", "v1"],
    ):
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
            cwd=repo,
            capture_output=True,
            check=True,
        )
    return repo


@pytest.fixture
def closed_port() -> int:
    """A local port nothing listens on."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]
