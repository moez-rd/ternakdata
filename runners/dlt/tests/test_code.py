"""Python ingestions: the code's dlt source, its incremental state across runs, and what
reaches the run's log."""

import base64
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import dlt
import pytest

from dlt_runner.code import CodeError, code_source
from dlt_runner.ingest import load
from dlt_runner.spec import PythonRunSpec, parse_spec

SECRET = "shh-the-api-key-42"

ORDERS = """
import json
from pathlib import Path

import dlt

SECRET = "shh-the-api-key-42"


@dlt.source
def shop(settings, secret):
    rows = json.loads(Path(settings["path"]).read_text())

    @dlt.resource(primary_key="id", write_disposition="append")
    def orders(updated=dlt.sources.incremental("id")):
        assert secret == SECRET
        yield from rows

    return orders
"""


def jwt() -> str:
    """A run token as the runner reads it: only exp and iat matter here."""
    now = int(time.time())
    claims = base64.urlsafe_b64encode(json.dumps({"exp": now + 3600, "iat": now}).encode())
    return f"eyJhbGciOiJub25lIn0.{claims.decode().rstrip('=')}.c2ln"


def python_spec(files: dict[str, str], **changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "ingestion": "ingestion_01a24b26",
        "kind": "python",
        "source": {"folder": "ingest", "main": "shop/orders.py", "function": "shop"},
        "code": {"version": 1, "files": files},
        "connection": {"kind": "custom", "settings": {}},
        "secret": SECRET,
        "target": {
            "kind": "tables",
            "catalog_uri": "http://127.0.0.1:9/catalog",
            "warehouse": "01a24a9e-6ded-7529-9ec5-3b32d7c58cf1/lab",
            "namespace": "shop_raw",
            "bucket": "ternakdata-01a24ae3",
            "auth": {"token": jwt(), "exchange_url": "http://127.0.0.1:9/oauth/token"},
            "storage": {
                "endpoint": "http://127.0.0.1:9",
                "access_key": "key",
                "secret_key": "storage-secret",
                "session_token": "session",
            },
        },
    }
    data.update(changes)
    return data


def parsed(data: dict[str, Any]) -> PythonRunSpec:
    spec = parse_spec(json.dumps(data))
    assert isinstance(spec, PythonRunSpec)
    return spec


def test_an_incremental_run_reads_only_new_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RUNTIME__DLTHUB_TELEMETRY", "false")
    rows = tmp_path / "orders.json"
    data = python_spec(
        {"shop/orders.py": ORDERS},
        connection={"kind": "custom", "settings": {"path": str(rows)}},
    )
    destination = dlt.destinations.filesystem(bucket_url=(tmp_path / "lake").as_uri())

    def run() -> int:
        # A new working directory each time, as each run is a new process: the cursor
        # comes back from the destination.
        with code_source(parsed(data)) as source:
            [table] = load(parsed(data), source, destination, "shop_raw")
        assert table.name == "orders"
        return table.rows

    rows.write_text(json.dumps([{"id": 1}, {"id": 2}]))
    assert run() == 2
    rows.write_text(json.dumps([{"id": 1}, {"id": 2}, {"id": 3}]))
    assert run() == 1


def test_the_code_gets_only_what_it_takes(tmp_path: Path) -> None:
    files = {
        "shop/orders.py": "import dlt\n\n"
        "def shop():\n"
        "    return dlt.resource([{'id': 1}], name='orders')\n",
    }

    with code_source(parsed(python_spec(files))) as source:
        assert list(source.resources) == ["orders"]


def test_a_function_that_gives_no_source_is_refused() -> None:
    files = {"shop/orders.py": "def shop(settings):\n    return 42\n"}

    with pytest.raises(CodeError, match="gives no dlt source"):
        with code_source(parsed(python_spec(files))):
            pass


def test_a_missing_function_is_named() -> None:
    files = {"shop/orders.py": "x = 1\n"}

    with pytest.raises(CodeError, match="shop/orders.py has no function shop"):
        with code_source(parsed(python_spec(files))):
            pass


def test_code_paths_stay_in_the_code_folder() -> None:
    for path in ("../escape.py", "/abs.py", "a//b.py", "a\\b.py"):
        with pytest.raises(ValueError):
            parse_spec(json.dumps(python_spec({path: "", "shop/orders.py": ""})))


def test_python_selects_no_tables() -> None:
    with pytest.raises(ValueError, match="no select"):
        parse_spec(json.dumps(python_spec({"shop/orders.py": ""}, select=["orders"])))


def test_the_secret_never_reaches_the_log() -> None:
    leaky = (
        "import logging, sys\n"
        "def shop(secret):\n"
        "    print('the key is', secret)\n"
        "    print('again', secret, file=sys.stderr)\n"
        "    logging.getLogger('shop').warning('key %s', secret)\n"
        "    raise ValueError(f'refused {secret}')\n"
    )

    done = subprocess.run(
        [sys.executable, "-m", "dlt_runner"],
        input=json.dumps(python_spec({"shop/orders.py": leaky})),
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert done.returncode == 1, done.stderr
    # stdout holds only the result, though the code printed.
    [line] = done.stdout.splitlines()
    assert json.loads(line)["error"] == "ValueError: refused ***"
    assert "the key is ***" in done.stderr
    assert "Traceback" in done.stderr
    assert SECRET not in done.stderr + done.stdout
