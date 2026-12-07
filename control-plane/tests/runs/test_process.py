"""ProcessRunner with small Python scripts standing in for the runner."""

import sys
from datetime import timedelta

import pytest

from control_plane.ports import NodeResult, RunOutcome, TableRows
from control_plane.runs.process import ProcessRunner

pytestmark = pytest.mark.anyio

SPEC = {"pipeline": "pipeline_1", "tables": [{"name": "orders", "mode": "replace"}]}


def runner(script: str, timeout: float = 30) -> ProcessRunner:
    return ProcessRunner([sys.executable, "-c", script], timedelta(seconds=timeout))


async def test_reads_the_spec_and_returns_the_result() -> None:
    script = """
import json, sys
spec = json.load(sys.stdin)
print("dlt says hello")  # anything before the last line is ignored
rows = [{"name": t["name"], "rows": 7} for t in spec["tables"]]
print(json.dumps({"status": "succeeded", "tables": rows, "error": None}))
"""
    outcome = await runner(script).run(SPEC)

    assert outcome == RunOutcome(status="succeeded", tables=(TableRows("orders", 7),))


async def test_failed_run() -> None:
    script = """
import json, sys
print(json.dumps({"status": "failed", "tables": [], "error": "OperationalError: refused"}))
sys.exit(1)
"""
    outcome = await runner(script).run(SPEC)

    assert outcome == RunOutcome(status="failed", error="OperationalError: refused")


async def test_reads_a_dbt_result() -> None:
    script = """
import json
node = {"name": "fct_sales", "kind": "model", "status": "error", "seconds": 0.5,
        "message": "Database Error", "relation": "lab.mart.fct_sales"}
print(json.dumps({"status": "failed", "commit": "abc123", "nodes": [node], "error": "1 of 1"}))
"""
    outcome = await runner(script).run(SPEC)

    assert outcome == RunOutcome(
        status="failed",
        commit="abc123",
        nodes=(
            NodeResult(
                name="fct_sales",
                kind="model",
                status="error",
                seconds=0.5,
                message="Database Error",
                relation="lab.mart.fct_sales",
            ),
        ),
        error="1 of 1",
    )


@pytest.mark.parametrize(
    "output",
    [
        "",
        "not json",
        '{"status": "maybe", "tables": []}',
        '{"status": "failed", "nodes": [{"name": "x", "kind": "model", "status": "odd"}]}',
    ],
)
async def test_no_result(output: str) -> None:
    outcome = await runner(f"import sys; print({output!r}); sys.exit(3)").run(SPEC)

    assert outcome == RunOutcome(
        status="failed", error="The runner stopped without a result (exit code 3)"
    )


async def test_too_long_a_run_is_stopped() -> None:
    outcome = await runner("import time; time.sleep(30)", timeout=0.5).run(SPEC)

    assert outcome.status == "failed"
    assert outcome.error == "The run took longer than 0:00:00.500000 and was stopped"


async def test_missing_command() -> None:
    outcome = await ProcessRunner(["no-such-runner-command"], timedelta(seconds=5)).run(SPEC)

    assert outcome.status == "failed"
    assert outcome.error is not None
    assert outcome.error.startswith("The runner could not be started (no-such-runner-command)")
