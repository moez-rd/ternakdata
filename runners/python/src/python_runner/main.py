"""Entry point: reads a RunSpec from stdin, runs it, writes a RunResult to stdout.

    python-runner < spec.json
    python-runner --offline-after-fetch < spec.json   # as the orchestrator starts it
    python-runner --print-schema   # the RunSpec's JSON Schema (spec.schema.json)

stdout carries only the result, as one JSON line, so the caller can read it whatever the
code prints: the code's output goes to stderr, the run's log. The exit code is 0 when
the run succeeded, 1 when it failed (the result says why) and 2 when the spec itself is
not valid. With --offline-after-fetch, the code is fetched before the run goes offline
(python_runner.offline), and none of it runs before.
"""

import json
import logging
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

from pydantic import ValidationError

from python_runner.context import CONTEXT_VARIABLE
from python_runner.spec import (
    GitCode,
    PythonResult,
    RunContext,
    RunResult,
    RunSpec,
    is_notebook,
)

logger = logging.getLogger("python_runner")

# A JWT, such as a run token renewed during the run, which the spec does not hold.
JWT = re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+")
# Where the orchestrator mounts the packages of the version's requirements.txt.
ENVIRONMENT = Path("/environment")


def main() -> int:
    arguments = sys.argv[1:]
    if arguments == ["--print-schema"]:
        # The spec's JSON Schema: the control plane's tests check what it sends against it.
        print(json.dumps(RunSpec.model_json_schema(), indent=2))
        return 0
    if arguments not in ([], ["--offline-after-fetch"]):
        print(
            "usage: python-runner [--offline-after-fetch | --print-schema] < spec.json",
            file=sys.stderr,
        )
        return 2
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    # From here on, whatever writes to stdout writes to stderr instead.
    result_out = _take_stdout()
    try:
        spec = RunSpec.model_validate_json(sys.stdin.read())
    except ValidationError as exc:
        # Pydantic's message shows the bad values, which may be secrets: only say where.
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
        return _finish(
            result_out, RunResult(status="failed", error=f"Invalid run spec: {fields}"), 2
        )

    fetched = None
    if arguments == ["--offline-after-fetch"]:
        from python_runner.offline import go_offline

        def fetched() -> None:
            go_offline(lambda line: _say(result_out, line))

    result = run(spec, fetched)
    return _finish(result_out, result, 0 if result.status == "succeeded" else 1)


def run(spec: RunSpec, fetched: Callable[[], None] | None = None) -> RunResult:
    """Fetches the code, calls `fetched`, then runs the main file in a process of its own."""
    from python_runner.code import CodeError, describe, fetch, main_file
    from python_runner.offline import StillOnline

    with tempfile.TemporaryDirectory(
        prefix="ternakdata-python-", ignore_cleanup_errors=True
    ) as tmp:
        workdir = Path(tmp)
        commit = None
        try:
            logger.info("fetching the code: %s", describe(spec.code))
            commit = fetch(spec.code, workdir / "code")
            main = main_file(workdir / "code", spec.main)
            if fetched is not None:
                logger.info("fetched the code: waiting to be taken off the internet")
                fetched()
            logger.info("running %s", spec.main)
            error = execute(spec, workdir, main)
        except (CodeError, StillOnline) as exc:
            return _failed(spec, str(exc), commit)
        except Exception as exc:
            logger.exception("run failed")
            return _failed(spec, f"{type(exc).__name__}: {_first_line(exc)}", commit)

    if error is None:
        return RunResult(status="succeeded", result=PythonResult(commit=commit))
    return _failed(spec, error, commit)


def execute(spec: RunSpec, workdir: Path, main: Path) -> str | None:
    """Runs the main file in a process of its own (python_runner.execute), in the code's
    folder (a notebook's cells run in the notebook's), with the run's context but not its
    spec. Returns why it failed, or None."""
    context = workdir / "context.json"
    context.touch(mode=0o600)
    context.write_text(context_json(spec), encoding="utf-8")
    error_file = workdir / "error.txt"
    # The main file's folder, as `python <main file>` has it, then the version's packages.
    # Spark's Python workers get the same.
    path = [str(main.parent)] + ([str(ENVIRONMENT)] if ENVIRONMENT.is_dir() else [])
    env = os.environ | {
        CONTEXT_VARIABLE: str(context),
        "PYTHONPATH": os.pathsep.join(path),
        # What it prints reaches the run's log as it prints it.
        "PYTHONUNBUFFERED": "1",
    }
    if is_notebook(spec.main):
        from python_runner.notebook import kernel_environment

        env |= kernel_environment(workdir)
    done = subprocess.run(
        [sys.executable, "-m", "python_runner.execute", str(main), str(error_file)],
        cwd=workdir / "code",
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=2,
        stderr=2,
        check=False,
    )
    if done.returncode == 0:
        return None
    if error_file.is_file():
        return error_file.read_text(encoding="utf-8").strip()
    if done.returncode < 0:
        return f"{spec.main} was stopped by signal {-done.returncode}"
    return f"{spec.main} stopped with exit code {done.returncode}"


def context_json(spec: RunSpec) -> str:
    """The RunContext of the spec, with its tokens: the code needs them."""
    data = RunContext(
        spark=spec.spark, parameters=spec.parameters, output_uri=spec.output_uri
    ).model_dump(mode="json")
    for catalog, given in zip(data["spark"]["catalogs"], spec.spark.catalogs, strict=True):
        catalog["auth"]["token"] = given.auth.token.get_secret_value()
    return json.dumps(data)


def _failed(spec: RunSpec, error: str, commit: str | None) -> RunResult:
    return RunResult(status="failed", result=PythonResult(commit=commit), error=_scrub(error, spec))


def _first_line(error: BaseException) -> str:
    lines = str(error).strip().splitlines()
    return lines[0] if lines else ""


def _scrub(message: str, spec: RunSpec) -> str:
    """The message without any secret from the spec."""
    secrets = [catalog.auth.token for catalog in spec.spark.catalogs]
    if isinstance(spec.code, GitCode) and spec.code.token is not None:
        secrets.append(spec.code.token)
    for secret in secrets:
        if secret.get_secret_value():
            message = message.replace(secret.get_secret_value(), "***")
    return JWT.sub("***", message)


def _take_stdout() -> TextIO:
    """Keeps the real stdout for the result, and points file descriptor 1 at stderr."""
    sys.stdout.flush()
    result_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return os.fdopen(result_fd, "w", encoding="utf-8")


def _say(out: TextIO, line: str) -> None:
    out.write(line + "\n")
    out.flush()


def _finish(out: TextIO, result: RunResult, code: int) -> int:
    _say(out, result.model_dump_json())
    return code


if __name__ == "__main__":
    sys.exit(main())
