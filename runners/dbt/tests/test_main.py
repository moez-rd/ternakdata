import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from dbt_runner import local_spark
from dbt_runner.main import _summary, run
from dbt_runner.offline import StillOnline
from dbt_runner.spec import NodeResult, RunSpec


def run_cli(
    spec: dict[str, Any], env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "dbt_runner"],
        input=json.dumps(spec),
        env={**os.environ, **(env or {})},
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
        "error": "Invalid run spec: code.git.ref",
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


def test_a_run_whose_spark_cannot_start_fails_with_the_commit(
    spec: dict[str, Any], repository: Path, tmp_path: Path
) -> None:
    spec["code"] |= {"url": repository.as_uri(), "token": None}

    done = run_cli(spec, env={"SPARK_HOME": str(tmp_path / "no-spark")})

    assert done.returncode == 1
    result = json.loads(done.stdout)
    assert result["status"] == "failed"
    assert result["result"]["commit"] is not None
    assert result["error"].startswith("The run's Spark could not start")


def test_a_run_left_online_runs_none_of_its_code(
    spec: dict[str, Any], repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec["code"] |= {"url": repository.as_uri(), "token": None}

    def left_online() -> None:
        raise StillOnline("The run was not taken off the internet within 60 seconds")

    def no_spark() -> None:
        raise AssertionError("Spark started while the run was online")

    monkeypatch.setattr(local_spark, "local_spark", no_spark)

    result = run(RunSpec.model_validate(spec), left_online)

    assert result.status == "failed"
    assert result.error == "The run was not taken off the internet within 60 seconds"
    assert result.result is not None
    assert result.result.commit is not None


def test_a_workspace_run_runs_the_version_s_files(
    spec: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    spec["code"] = {
        "kind": "workspace",
        "version": 4,
        "files": {"dbt/dbt_project.yml": "name: shop\n", "dbt/models/a.sql": "select 1"},
    }
    seen: list[Path] = []

    def left_online() -> None:
        raise StillOnline("offline")

    def look(project: Path, workdir: Path) -> None:
        seen.append(project)
        assert (project / "models" / "a.sql").read_text() == "select 1"

    monkeypatch.setattr("dbt_runner.transform.install_packages", look)

    result = run(RunSpec.model_validate(spec), left_online)

    assert (result.status, result.error) == ("failed", "offline")
    assert result.result is not None and result.result.commit is None
    assert [path.name for path in seen] == ["dbt"]


def test_unknown_arguments_exit_with_2(spec: dict[str, Any]) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "dbt_runner", "--offline"],
        input=json.dumps(spec),
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert done.returncode == 2
    assert done.stdout == ""
