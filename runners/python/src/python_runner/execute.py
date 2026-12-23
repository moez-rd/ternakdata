"""Runs the main file as `python <main file>` would, or a notebook with nbclient
(python_runner.notebook), in a process of its own that the runner starts
(python_runner.main), which never gets the spec: its code may hold a secret the code
must not see.

    python -m python_runner.execute <main file> <error file>

The exit code is the code's. When it is not 0, the error file says why in one line, and
the traceback is on stderr, in the run's log.
"""

import logging
import runpy
import sys
import traceback
from pathlib import Path

from python_runner.spark_errors import with_access


def main() -> int:
    main_file, error_file = Path(sys.argv[1]), Path(sys.argv[2])
    # As `python <main file>` has it: the main file's folder first. The runner put it
    # first on PYTHONPATH; -m put the working folder before it.
    del sys.path[0]
    sys.argv = [str(main_file)]
    _log_to_stderr()
    from python_runner.context import current

    run = current()
    # Renewed from the start, so it is valid whenever the code first needs it.
    run.keep_token()
    if main_file.suffix == ".ipynb":
        from python_runner.notebook import run_notebook

        return run_notebook(main_file, run, error_file)
    try:
        runpy.run_path(str(main_file), run_name="__main__")
    except SystemExit as stop:
        return _stopped(stop, main_file.name, error_file)
    except BaseException as error:
        traceback.print_exc()
        reason = with_access(_first_line(error))
        _say(error_file, f"{main_file.name} failed: {type(error).__name__}: {reason}")
        return 1
    return 0


def _stopped(stop: SystemExit, name: str, error_file: Path) -> int:
    """The exit code of sys.exit(), and why it is not 0."""
    code = stop.code
    if code is None or code == 0:
        return 0
    if isinstance(code, int):
        _say(error_file, f"{name} exited with code {code}")
        return code
    # sys.exit("message"): Python prints it and exits with 1.
    print(code, file=sys.stderr)
    _say(error_file, f"{name} exited: {_first_line(code)}")
    return 1


def _log_to_stderr() -> None:
    """The runner's own messages (Spark starting) in the run's log, leaving the root logger
    to the code."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    runner = logging.getLogger("python_runner")
    runner.addHandler(handler)
    runner.setLevel(logging.INFO)
    runner.propagate = False


def _say(error_file: Path, line: str) -> None:
    error_file.write_text(line, encoding="utf-8")


def _first_line(error: object) -> str:
    lines = str(error).strip().splitlines()
    return lines[0] if lines else ""


if __name__ == "__main__":
    sys.exit(main())
