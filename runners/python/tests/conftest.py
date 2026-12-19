import base64
import json
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

GIT_TOKEN = "git-t0ken"
EXCHANGE_URL = "http://control-plane:8000/oauth/token"


def run_token(catalog: str, lifetime: int = 3600) -> str:
    """Stands in for a run token: a JWT the runner reads only the times of, renewed after
    the tests end."""

    def part(data: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")

    now = int(time.time())
    claims = {"sub": f"catalog:{catalog}:writer", "iat": now, "exp": now + lifetime}
    return f"{part({'alg': 'RS256'})}.{part(claims)}.c2lnbmF0dXJl"


def make_spec(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "transformation": "transformation_01a24b26",
        "code": {
            "kind": "workspace",
            "version": 3,
            "files": {"jobs/daily.py": "print('daily')\n"},
        },
        "main": "jobs/daily.py",
        "spark": {
            "catalogs": [
                {
                    "name": name,
                    "uri": "http://lakekeeper:8181/catalog",
                    "warehouse": f"01a24a9e-6ded-7529-9ec5-3b32d7c58cf1/{name}",
                    "auth": {"token": run_token(name), "exchange_url": EXCHANGE_URL},
                }
                for name in ("lab", "raw")
            ],
            "volume_signer_uri": "http://control-plane:8000/volume-signer",
            "default_catalog": "lab",
            "default_namespace": "analytics",
        },
        "parameters": [
            {"name": "day", "type": "date", "value": "2026-12-19"},
            {"name": "limit", "type": "integer", "value": 7},
            {"name": "ratio", "type": "number", "value": 0.5},
            {"name": "dry_run", "type": "boolean", "value": False},
            {"name": "label", "type": "string", "value": "nightly"},
        ],
    }
    data.update(changes)
    return data


@pytest.fixture
def spec() -> dict[str, Any]:
    return make_spec()


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    """A repository with jobs/daily.py, on branch main."""
    repo = tmp_path / "origin"
    (repo / "jobs").mkdir(parents=True)
    (repo / "jobs" / "daily.py").write_text("print('from git')\n", encoding="utf-8")
    for args in (
        ["init", "--quiet", "--initial-branch", "main"],
        ["add", "."],
        ["commit", "--quiet", "-m", "first"],
    ):
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
            cwd=repo,
            capture_output=True,
            check=True,
        )
    return repo
