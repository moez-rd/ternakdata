"""Entry point: reads a RunSpec from stdin, runs it, writes a RunResult to stdout.

    dlt-runner < spec.json

stdout carries only the result, as one JSON line, so the caller can read it whatever
dlt logs or code prints: everything else goes to stderr, the run's log, without the spec's
secrets. The exit code is 0 when the run succeeded, 1 when it failed (the result says
why) and 2 when the spec itself is not valid.
"""

import logging
import os
import re
import sys
from typing import Any, TextIO

from pydantic import ValidationError

from dlt_runner.spec import FilesResult, IngestResult, RunResult, RunSpec, VolumeTarget, parse_spec

logger = logging.getLogger("dlt_runner")

# A JWT, such as a run token renewed during the run, which the spec does not hold.
JWT = re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+")


# The result's stream: stdout as the process got it. Set by main.
_result: TextIO = sys.stdout


class Scrubbed:
    """A text stream that writes to `stream` without the spec's secrets or any run token."""

    def __init__(self, stream: TextIO, secrets: list[str]) -> None:
        self.stream = stream
        self.secrets = secrets

    def write(self, text: str) -> int:
        for secret in self.secrets:
            text = text.replace(secret, "***")
        return self.stream.write(JWT.sub("***", text))

    def __getattr__(self, name: str) -> Any:
        return getattr(self.stream, name)


def main() -> int:
    global _result
    text = sys.stdin.read()
    # Only the result goes to stdout: what else writes there, dlt or the code of a Python
    # ingestion, even a process it starts, goes to stderr.
    sys.stdout.flush()
    _result = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    try:
        spec = parse_spec(text)
    except ValidationError as exc:
        # Pydantic's message shows the bad values, which may be secrets: only say where.
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
        return _finish(RunResult(status="failed", error=f"Invalid run spec: {fields}"), 2)
    log: Any = Scrubbed(sys.stderr, _secrets(spec))
    sys.stdout = sys.stderr = log
    logging.basicConfig(
        stream=log,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        force=True,
    )

    if isinstance(spec.target, VolumeTarget):
        return _copy(spec)
    # Imported here: dlt and its dependencies take a while to load, and a bad spec
    # should not wait for them.
    from dlt_runner.ingest import ingest

    try:
        tables = ingest(spec)
    except Exception as exc:
        logger.exception("run failed")
        return _finish(RunResult(status="failed", error=safe_message(exc, spec)), 1)
    return _finish(RunResult(status="succeeded", result=IngestResult(tables=tables)), 0)


def _copy(spec: RunSpec) -> int:
    """Copies files into a volume. The run fails when any file does, with the count of
    each item's files either way, and the next run tries the failed ones again."""
    from dlt_runner.volume import copy_files

    try:
        files, failure = copy_files(spec)
    except Exception as exc:
        logger.exception("run failed")
        return _finish(RunResult(status="failed", error=safe_message(exc, spec)), 1)
    result = FilesResult(files=files)
    if failure is not None:
        return _finish(RunResult(status="failed", result=result, error=scrub(failure, spec)), 1)
    return _finish(RunResult(status="succeeded", result=result), 0)


def _finish(result: RunResult, code: int) -> int:
    print(result.model_dump_json(), file=_result, flush=True)
    return code


def safe_message(error: BaseException, spec: RunSpec) -> str:
    """The innermost cause's first line, without any secret from the spec."""
    while True:
        # dlt wraps the real error: IngestionStepFailed.exception, or __cause__.
        inner = getattr(error, "exception", None) or error.__cause__
        if not isinstance(inner, BaseException):
            break
        error = inner
    lines = str(error).strip().splitlines()
    return scrub(f"{type(error).__name__}: {lines[0]}" if lines else type(error).__name__, spec)


def scrub(message: str, spec: RunSpec) -> str:
    """`message` without any secret from the spec, or a run token."""
    for secret in _secrets(spec):
        message = message.replace(secret, "***")
    return JWT.sub("***", message)


def _secrets(spec: RunSpec) -> list[str]:
    values = [spec.secret, spec.target.auth.token]
    if not isinstance(spec.target, VolumeTarget):
        values += [spec.target.storage.secret_key, spec.target.storage.session_token]
    return [value.get_secret_value() for value in values if value and value.get_secret_value()]


if __name__ == "__main__":
    sys.exit(main())
