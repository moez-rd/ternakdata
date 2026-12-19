import json
import subprocess
import sys
from pathlib import Path

from python_runner.spec import RunSpec

# Committed for the control plane, whose tests check the specs it makes against it.
SCHEMA = Path(__file__).parents[1] / "spec.schema.json"


def test_the_schema_is_printed() -> None:
    done = subprocess.run(
        [sys.executable, "-m", "python_runner", "--print-schema"],
        capture_output=True,
        text=True,
        check=True,
    )

    assert json.loads(done.stdout) == RunSpec.model_json_schema()


def test_the_committed_schema_is_current() -> None:
    assert json.loads(SCHEMA.read_text(encoding="utf-8")) == RunSpec.model_json_schema(), (
        "Run: uv run python-runner --print-schema > spec.schema.json"
    )
