"""Runs a notebook (.ipynb) as a run's main file, in the process python_runner.execute
starts: nbclient runs its cells in order on an IPython kernel in the run's container,
with the run's parameters in a cell of their own. The executed notebook, with its
outputs, is kept as the run's output, also when a cell fails: up to that cell.

The kernel runs the code; this process only drives it, and keeps the output with the run
token.
"""

import logging
import os
import re
import sys
import time
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from python_runner.context import Run
from python_runner.spark_errors import with_access
from python_runner.spec import Parameter
from python_runner.tables import spark_bundle

if TYPE_CHECKING:
    from nbformat import NotebookNode

logger = logging.getLogger(__name__)

# The cell whose values the run's parameters replace, as papermill tags it.
PARAMETERS_TAG = "parameters"
# The cell the runner adds after it, with the run's values.
INJECTED_TAG = "injected-parameters"
MEDIA_TYPE = "application/x-ipynb+json"
# The most the control plane keeps of a run's output (runs/outputs.py).
MAX_OUTPUT = 20 * 1024 * 1024
TRIES = 3
TIMEOUT_SECONDS = 60
# Terminal colours, as IPython puts them in tracebacks.
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# Each kernel renews its run token from its start, as the code may need it at any time, and
# shows DataFrames as tables.
KERNEL_CONFIG = """\
c.IPKernelApp.exec_lines = [
    "__import__('python_runner.context').context.current().keep_token()",
    "__import__('python_runner.tables').tables.register(get_ipython())",
]
c.HistoryManager.enabled = False
# What processes write to the kernel's own stdout and stderr, such as the Spark server it
# starts, goes to the run's log, not into the cell that started them.
c.IPKernelApp.capture_fd_output = False
"""


def kernel_environment(workdir: Path) -> dict[str, str]:
    """What the process that drives the kernel needs in its environment: IPython's and
    Jupyter's folders in the run's own, and the kernel's settings there."""
    profile = workdir / "ipython" / "profile_default"
    profile.mkdir(parents=True)
    (profile / "ipython_kernel_config.py").write_text(KERNEL_CONFIG, encoding="utf-8")
    return {
        "IPYTHONDIR": str(workdir / "ipython"),
        "JUPYTER_RUNTIME_DIR": str(workdir / "jupyter"),
        "JUPYTER_PLATFORM_DIRS": "1",
    }


def run_notebook(main: Path, run: Run, error_file: Path) -> int:
    """Runs the notebook and keeps it. Returns 0, or 1 with the reason in `error_file`."""
    import nbformat
    from nbclient.exceptions import CellExecutionError, DeadKernelError

    notebook = nbformat.read(main, as_version=4)
    if notebook.nbformat_minor < 5:
        # Cell ids, which the injected cell has.
        notebook = nbformat.v4.upgrade(notebook, from_version=4, from_minor=notebook.nbformat_minor)
    inject_parameters(notebook, run.context.parameters)
    failed: dict[str, int] = {}
    error = None
    try:
        _client(notebook, main, failed).execute()
    except CellExecutionError as failure:
        print(ANSI.sub("", str(failure)), file=sys.stderr)
        cell = f"Cell [{failed['count']}]" if "count" in failed else "A cell"
        reason = with_access(_first_line(failure.evalue))
        error = f"{cell} of {main.name} failed: {failure.ename}: {reason}"
    except DeadKernelError:
        error = f"The kernel of {main.name} stopped: it may have run out of memory"
    not_kept = keep_output(notebook, run)
    if not_kept is not None:
        error = f"{error}. {not_kept}" if error else not_kept
    if error is None:
        return 0
    error_file.write_text(error, encoding="utf-8")
    return 1


def inject_parameters(notebook: NotebookNode, parameters: list[Parameter]) -> None:
    """Adds a cell with the run's parameters as variables after the cell tagged
    `parameters`, or first when there is none, as papermill does."""
    if not parameters:
        return
    import nbformat

    cell = nbformat.v4.new_code_cell(
        parameters_source(parameters), metadata={"tags": [INJECTED_TAG]}
    )
    tagged = [
        index
        for index, given in enumerate(notebook.cells)
        if PARAMETERS_TAG in given.get("metadata", {}).get("tags", [])
    ]
    notebook.cells.insert(tagged[0] + 1 if tagged else 0, cell)


def parameters_source(parameters: list[Parameter]) -> str:
    lines = ["# Parameters of this run"]
    if any(parameter.type == "date" for parameter in parameters):
        lines.append("from datetime import date as _date")
    for parameter in parameters:
        value = parameter.python_value()
        literal = (
            f"_date({value.year}, {value.month}, {value.day})"
            if isinstance(value, date)
            else repr(value)
        )
        lines.append(f"{parameter.name} = {literal}")
    return "\n".join(lines)


def keep_output(notebook: NotebookNode, run: Run) -> str | None:
    """Sends the executed notebook to the control plane. Returns why it could not."""
    import nbformat

    uri = run.context.output_uri
    if uri is None:
        return "The run has nowhere to keep the executed notebook"
    body = nbformat.writes(notebook).encode("utf-8")
    if len(body) > MAX_OUTPUT:
        return (
            f"The executed notebook was not kept: it is {len(body) / 2**20:.1f} MB, over the "
            f"{MAX_OUTPUT // 2**20} MB a run keeps. Print less, or show fewer rows and images"
        )
    for attempt in range(1, TRIES + 1):
        request = Request(
            uri,
            data=body,
            method="PUT",
            headers={
                "Authorization": f"Bearer {run.keep_token().value}",
                "Content-Type": MEDIA_TYPE,
            },
        )
        try:
            with urlopen(request, timeout=TIMEOUT_SECONDS):
                logger.info("kept the executed notebook (%d bytes)", len(body))
                return None
        except HTTPError as refused:
            if refused.code < 500 or attempt == TRIES:
                return f"The executed notebook was not kept: {_detail(refused)}"
        except (URLError, OSError) as failed:
            if attempt == TRIES:
                return f"The executed notebook was not kept: {failed}"
        time.sleep(2 * attempt)
    raise AssertionError("unreachable")


def show_sql(statement: str) -> None:
    """Runs a SQL cell (one the editor marks with the language sql) on the run's Spark, in
    the kernel, and shows the first rows a query returns."""
    from IPython.display import display
    from ternakdata import spark

    frame = spark.sql(statement)
    # A statement such as CREATE TABLE or INSERT returns no columns, and nothing to show.
    if frame.columns:
        # Not display(frame): IPython only prints what fails while it shows something, and a
        # query that fails must fail its cell.
        display(spark_bundle(frame), raw=True)


def _client(notebook: NotebookNode, main: Path, failed: dict[str, int]) -> Any:
    """nbclient's NotebookClient, which also writes what the cells print to the run's log
    as they print it, says which cell runs, runs SQL cells on Spark, and puts the failed
    cell's number in `failed`."""
    from nbclient import NotebookClient
    from traitlets.config import Config

    code = [index for index, cell in enumerate(notebook.cells) if cell.cell_type == "code"]
    position = {index: number for number, index in enumerate(code, start=1)}

    class LoggingClient(NotebookClient):
        def output(
            self, outs: list[Any], msg: dict[str, Any], display_id: str | None, cell_index: int
        ) -> Any:
            if msg.get("msg_type") == "stream":
                sys.stderr.write(msg["content"].get("text", ""))
                sys.stderr.flush()
            return super().output(outs, msg, display_id, cell_index)

    sql: dict[int, str] = {}

    def started(cell: Any, cell_index: int) -> None:
        logger.info("cell %d of %d", position.get(cell_index, 0), len(code))
        if cell.get("metadata", {}).get("language") == "sql":
            # The kernel runs Python: it gets the statement to run on the run's Spark.
            sql[cell_index] = cell.source
            cell.source = f"__import__('python_runner.notebook').notebook.show_sql({cell.source!r})"

    def sent(cell: Any, cell_index: int) -> None:
        if cell_index in sql:
            cell.source = sql.pop(cell_index)

    def errored(cell: Any, cell_index: int, execute_reply: Any) -> None:
        if cell.get("execution_count") is not None:
            failed["count"] = cell["execution_count"]

    return LoggingClient(
        notebook,
        # The runner's own kernel, whatever kernel the notebook names.
        kernel_name="python3",
        # As Jupyter runs a notebook: in its folder. The run's timeout bounds it.
        resources={"metadata": {"path": str(main.parent)}},
        timeout=None,
        allow_errors=False,
        record_timing=True,
        on_cell_execute=started,
        on_cell_complete=sent,
        on_cell_error=errored,
        # Kernel and client talk over sockets in the run's folder, not TCP ports, where
        # the system has them.
        config=Config({"KernelManager": {"transport": "ipc"}}) if os.name == "posix" else Config(),
    )


def _detail(refused: HTTPError) -> str:
    try:
        text = refused.read().decode("utf-8", "replace")
    except OSError:
        text = ""
    return f"{refused.code} {text[:300]}".strip()


def _first_line(text: str) -> str:
    lines = str(text).strip().splitlines()
    return lines[0] if lines else ""
