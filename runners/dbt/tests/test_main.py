import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from dbt_runner.main import _summary
from dbt_runner.spec import NodeResult, RunSpec


def run_cli(spec: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "dbt_runner"],
        input=json.dumps(spec),
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_an_invalid_spec_exits_with_2_and_says_where(spec: dict[str, Any]) -> None:
    spec["code"]["ref"] = "-x"

    done = run_cli(spec)

    assert done.returncode == 2
    assert json.loads(done.stdout) == {
        "status": "failed",
        "result": None,
        "error": "Invalid run spec: code.ref",
    }
    assert spec["code"]["token"] not in done.stdout + done.stderr


def test_a_repository_that_cannot_be_cloned_exits_with_1(
    spec: dict[str, Any], tmp_path: Path
) -> None:
    spec["code"]["url"] = (tmp_path / "missing").as_uri()

    done = run_cli(spec)

    assert done.returncode == 1
    result = json.loads(done.stdout)
    assert result["status"] == "failed"
    assert result["result"] == {"commit": None, "nodes": []}
    assert result["error"]
    # stdout holds the result line only.
    assert len(done.stdout.splitlines()) == 1


RENEWED = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJjYXRhbG9nIn0.c2lnbmF0dXJl"


def test_the_summary_names_failed_nodes_without_secrets(spec: dict[str, Any]) -> None:
    run = RunSpec.model_validate(spec)
    secret = spec["spark"]["catalogs"][1]["auth"]["token"]
    nodes = [
        NodeResult(name="ok", kind="model", status="success", seconds=1),
        NodeResult(name=f"bad_{secret}", kind="model", status="error", seconds=1),
        # A run token renewed during the run: not in the spec, but a JWT.
        NodeResult(name=f"x{RENEWED}", kind="model", status="error", seconds=1),
        *(NodeResult(name=f"t{i}", kind="test", status="error", seconds=1) for i in range(6)),
    ]

    summary = _summary(nodes, run)

    assert summary == (
        "8 of 9 failed: bad_*** (model), x*** (model), t0 (test), t1 (test), t2 (test) and 3 more"
    )


def test_a_failure_without_failed_nodes_names_the_command(spec: dict[str, Any]) -> None:
    run = RunSpec.model_validate(spec)

    assert _summary([], run) == "dbt build failed"


def test_a_run_without_spark_fails_with_the_commit(
    spec: dict[str, Any], repository: Path, closed_port: int
) -> None:
    spec["code"] |= {"url": repository.as_uri(), "token": None}
    spec["spark"]["remote"] = f"sc://127.0.0.1:{closed_port}"

    done = run_cli(spec)

    assert done.returncode == 1
    result = json.loads(done.stdout)
    assert result["status"] == "failed"
    assert result["result"]["commit"] is not None
    assert result["error"].startswith(f"Spark Connect at 127.0.0.1:{closed_port} cannot be")
