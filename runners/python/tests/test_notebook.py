import json
import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import nbformat
import pytest
from python_runner.notebook import INJECTED_TAG, parameters_source
from python_runner.spec import Parameter


class Outputs:
    """Stands in for the control plane's run outputs endpoint: keeps what it is sent."""

    def __init__(self) -> None:
        self.kept: list[dict[str, Any]] = []
        self.status = 204
        outputs = self

        class Handler(BaseHTTPRequestHandler):
            def do_PUT(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                outputs.kept.append(
                    {"path": self.path, "headers": dict(self.headers), "body": body}
                )
                self.send_response(outputs.status)
                self.end_headers()
                if outputs.status >= 400:
                    self.wfile.write(b'{"detail":"Run 01a2 is not running"}')

            def log_message(self, format: str, *args: Any) -> None:
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.uri = f"http://127.0.0.1:{self.server.server_port}/run-outputs/v1/output"

    def notebook(self) -> nbformat.NotebookNode:
        assert len(self.kept) == 1
        return nbformat.reads(self.kept[0]["body"].decode(), as_version=4)


@pytest.fixture
def outputs() -> Iterator[Outputs]:
    outputs = Outputs()
    thread = threading.Thread(target=outputs.server.serve_forever, daemon=True)
    thread.start()
    yield outputs
    outputs.server.shutdown()


def notebook_spec(spec: dict[str, Any], outputs: Outputs, *cells: Any) -> dict[str, Any]:
    notebook = nbformat.v4.new_notebook(cells=list(cells))
    spec["code"]["files"] = {"jobs/daily.ipynb": nbformat.writes(notebook)}
    spec["main"] = "jobs/daily.ipynb"
    spec["output_uri"] = outputs.uri
    return spec


def code(source: str, *tags: str) -> nbformat.NotebookNode:
    return nbformat.v4.new_code_cell(source, metadata={"tags": list(tags)} if tags else {})


def run_cli(spec: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "python_runner"],
        input=json.dumps(spec),
        env=os.environ,
        capture_output=True,
        text=True,
        timeout=180,
    )


def texts(cell: nbformat.NotebookNode) -> str:
    return "".join(output.get("text", "") for output in cell.outputs)


def test_parameters_reach_the_notebook_after_its_parameters_cell(
    spec: dict[str, Any], outputs: Outputs
) -> None:
    notebook_spec(
        spec,
        outputs,
        nbformat.v4.new_markdown_cell("# Daily"),
        code("day = None\nlimit = 1", "parameters"),
        code(
            "from ternakdata import parameters\n"
            "print(day.isoformat(), limit * 2, type(day).__name__, label)\n"
            "print(parameters['label'] == label)"
        ),
    )

    done = run_cli(spec)

    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["status"] == "succeeded"
    kept = outputs.notebook()
    assert [cell.metadata.get("tags", []) for cell in kept.cells] == [
        [],
        ["parameters"],
        [INJECTED_TAG],
        [],
    ]
    assert texts(kept.cells[3]) == "2026-12-19 14 date nightly\nTrue\n"
    # What the cells print reaches the run's log too.
    assert "2026-12-19 14 date nightly" in done.stderr
    sent = outputs.kept[0]
    assert sent["path"] == "/run-outputs/v1/output"
    assert sent["headers"]["Content-Type"] == "application/x-ipynb+json"
    assert sent["headers"]["Authorization"] == f"Bearer {spec['auth']['token']}"


def test_a_catalog_that_is_not_found_may_be_one_without_access(
    spec: dict[str, Any], outputs: Outputs
) -> None:
    message = "(org.apache.iceberg.exceptions.NoSuchWarehouseException) A warehouse 'p/lab' does"
    notebook_spec(spec, outputs, code(f'raise ValueError("{message} not exist")'))
    spec["parameters"] = []

    error = json.loads(run_cli(spec).stdout)["error"]

    assert error.endswith(
        "A warehouse 'p/lab' not found, or the run's service account has no access"
    )


def test_a_refused_write_names_the_grant_and_the_table(
    spec: dict[str, Any], outputs: Outputs
) -> None:
    message = (
        "Job aborted\n\tat writer\nCaused by: Forbidden: Table action `can_write_data` forbidden "
        "on table 'ops.pay' in warehouse `01a2`"
    )
    notebook_spec(spec, outputs, code(f"raise ValueError({message!r})"))
    spec["parameters"] = []

    assert json.loads(run_cli(spec).stdout)["error"] == (
        "Cell [1] of daily.ipynb failed: ValueError: The run's service account has no write "
        "access to table 'ops.pay' in warehouse `01a2`"
    )


def test_a_failing_cell_fails_the_run_and_keeps_the_notebook_up_to_it(
    spec: dict[str, Any], outputs: Outputs
) -> None:
    notebook_spec(spec, outputs, code("print('before')"), code("1 / 0"), code("print('never')"))
    spec["parameters"] = []

    done = run_cli(spec)

    assert done.returncode == 1
    result = json.loads(done.stdout)
    assert result["error"] == "Cell [2] of daily.ipynb failed: ZeroDivisionError: division by zero"
    kept = outputs.notebook()
    assert texts(kept.cells[0]) == "before\n"
    assert kept.cells[1].outputs[0]["output_type"] == "error"
    assert kept.cells[2].outputs == []
    assert kept.cells[2].execution_count is None
    # The traceback is in the log, without terminal colours.
    assert "ZeroDivisionError" in done.stderr
    assert "\x1b[" not in done.stderr


def test_without_a_parameters_cell_the_parameters_come_first(
    spec: dict[str, Any], outputs: Outputs
) -> None:
    notebook_spec(spec, outputs, code("print(limit)"))

    done = run_cli(spec)

    assert done.returncode == 0, done.stderr
    kept = outputs.notebook()
    assert kept.cells[0].metadata["tags"] == [INJECTED_TAG]
    assert texts(kept.cells[1]) == "7\n"


def test_cells_run_in_the_notebooks_folder_beside_its_modules(
    spec: dict[str, Any], outputs: Outputs
) -> None:
    notebook_spec(
        spec, outputs, code("import os, helpers\nprint(sorted(os.listdir('.')), helpers.X)")
    )
    spec["code"]["files"]["jobs/helpers.py"] = "X = 42\n"

    done = run_cli(spec)

    assert done.returncode == 0, done.stderr
    assert texts(outputs.notebook().cells[1]) == "['daily.ipynb', 'helpers.py'] 42\n"


def test_what_processes_write_goes_to_the_log_not_the_cell(
    spec: dict[str, Any], outputs: Outputs
) -> None:
    # As the Spark server the kernel starts: its output is the run's log, not the notebook's.
    notebook_spec(
        spec,
        outputs,
        code(
            "import subprocess, sys\n"
            "subprocess.run([sys.executable, '-c', 'import os; os.write(2, b\"from-a-proc\")'])\n"
            "print('printed')"
        ),
    )

    done = run_cli(spec)

    assert done.returncode == 0, done.stderr
    assert texts(outputs.notebook().cells[1]) == "printed\n"
    assert "from-a-proc" in done.stderr


def test_an_output_the_control_plane_refuses_fails_the_run(
    spec: dict[str, Any], outputs: Outputs
) -> None:
    outputs.status = 409
    notebook_spec(spec, outputs, code("print('done')"))

    done = run_cli(spec)

    assert done.returncode == 1
    assert json.loads(done.stdout)["error"] == (
        'The executed notebook was not kept: 409 {"detail":"Run 01a2 is not running"}'
    )


def test_a_notebook_needs_somewhere_to_keep_its_output(spec: dict[str, Any]) -> None:
    spec["main"] = "jobs/daily.ipynb"

    done = run_cli(spec)

    assert done.returncode == 2
    assert json.loads(done.stdout)["error"] == "Invalid run spec: output_uri"


def test_parameters_become_python_literals() -> None:
    parameters = [
        Parameter(name="day", type="date", value="2026-12-19"),
        Parameter(name="label", type="string", value='it\'s "x"'),
        Parameter(name="ratio", type="number", value=0.5),
        Parameter(name="dry_run", type="boolean", value=True),
    ]

    source = parameters_source(parameters)

    assert source == (
        "# Parameters of this run\n"
        "from datetime import date as _date\n"
        "day = _date(2026, 12, 19)\n"
        "label = 'it\\'s \"x\"'\n"
        "ratio = 0.5\n"
        "dry_run = True"
    )
    names: dict[str, Any] = {}
    exec(source, names)
    assert names["label"] == 'it\'s "x"'


# A Spark for the kernel: it answers SQL with rows, with nothing, or with an error, as the
# statement says.
FAKE_SPARK = """\
import pyarrow as pa
from pyspark.sql.dataframe import DataFrame
from pyspark.sql.types import LongType, StructType
from python_runner.context import Run

class Frame(DataFrame):
    isStreaming = False
    def __new__(cls, *given, **named):
        return object.__new__(cls)
    def __init__(self, columns, fail=False):
        self.names, self.fail = columns, fail
    columns = property(lambda self: self.names)
    schema = property(lambda self: StructType().add("n", LongType()))
    def __repr__(self):
        return "DataFrame[n: bigint]"
    def limit(self, count):
        return self
    def toArrow(self):
        if self.fail:
            raise ValueError("division by zero")
        return pa.table({"n": [1, 2]})

class Session:
    def sql(self, statement):
        return Frame([] if "insert" in statement else ["n"], fail="1/0" in statement)

Run.spark = lambda self: Session()
"""


def sql(statement: str) -> nbformat.NotebookNode:
    return nbformat.v4.new_code_cell(statement, metadata={"language": "sql"})


def test_tables_are_kept_as_data_beside_their_html(spec: dict[str, Any], outputs: Outputs) -> None:
    notebook_spec(
        spec,
        outputs,
        code(FAKE_SPARK),
        sql("select n from orders"),
        code("Frame(['n'])"),
        code("import pandas as pd\ndisplay(pd.DataFrame({'n': [1, 2]}))\nprint('after')"),
        sql("insert into orders values (1)"),
    )
    spec["parameters"] = []

    done = run_cli(spec)

    assert done.returncode == 0, done.stderr
    kept = outputs.notebook()
    assert kept.cells[1].source == "select n from orders"
    for cell in kept.cells[1:4]:
        data = cell.outputs[0].data
        assert data["application/vnd.ternakdata.table+json"] == {
            "columns": [{"name": "n", "type": "bigint"}],
            "rows": [[1], [2]],
            "truncated": False,
        }
        assert "<table" in data["text/html"]
        assert "text/plain" in data
    assert texts(kept.cells[3]) == "after\n"
    # A statement that returns no columns shows nothing; the console says how long it took.
    assert kept.cells[4].outputs == []
    assert {"iopub.execute_input", "shell.execute_reply"} <= set(kept.cells[4].metadata.execution)


def test_a_sql_cell_whose_query_fails_as_it_is_read_fails_the_run(
    spec: dict[str, Any], outputs: Outputs
) -> None:
    notebook_spec(spec, outputs, code(FAKE_SPARK), sql("select 1/0 as n"), code("print('never')"))
    spec["parameters"] = []

    done = run_cli(spec)

    assert done.returncode == 1
    assert json.loads(done.stdout)["error"] == (
        "Cell [2] of daily.ipynb failed: ValueError: division by zero"
    )
    assert outputs.notebook().cells[2].execution_count is None
