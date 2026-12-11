"""Entry point: reads a RunSpec from stdin, runs it, writes a RunResult to stdout.

    ingest-runner < spec.json

stdout carries only the result, as one JSON line, so the caller can read it whatever
dlt logs: logs go to stderr. The exit code is 0 when the run succeeded, 1 when it
failed (the result says why) and 2 when the spec itself is not valid.
"""

import logging
import sys
from typing import assert_never

from pydantic import ValidationError

from ingest_runner.spec import PostgresSource, RestApiSource, RunResult, RunSpec

logger = logging.getLogger("ingest_runner")


def main() -> int:
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    try:
        spec = RunSpec.model_validate_json(sys.stdin.read())
    except ValidationError as exc:
        # Pydantic's message shows the bad values, which may be secrets: only say where.
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
        return _finish(RunResult(status="failed", error=f"Invalid run spec: {fields}"), 2)

    # Imported here: dlt and its dependencies take a while to load, and a bad spec
    # should not wait for them.
    from ingest_runner.ingest import ingest

    try:
        tables = ingest(spec)
    except Exception as exc:
        logger.exception("run failed")
        return _finish(RunResult(status="failed", error=_safe_message(exc, spec)), 1)
    return _finish(RunResult(status="succeeded", tables=tables), 0)


def _finish(result: RunResult, code: int) -> int:
    print(result.model_dump_json(), flush=True)
    return code


def _safe_message(error: BaseException, spec: RunSpec) -> str:
    """The innermost cause's first line, without any secret from the spec."""
    while True:
        # dlt wraps the real error: IngestionStepFailed.exception, or __cause__.
        inner = getattr(error, "exception", None) or error.__cause__
        if not isinstance(inner, BaseException):
            break
        error = inner
    lines = str(error).strip().splitlines()
    message = f"{type(error).__name__}: {lines[0]}" if lines else type(error).__name__
    for secret in _secrets(spec):
        message = message.replace(secret, "***")
    return message


def _secrets(spec: RunSpec) -> list[str]:
    values = [spec.storage.secret_key]
    match spec.source:
        case PostgresSource():
            values.append(spec.source.password)
        case RestApiSource():
            if spec.source.secret is not None:
                values.append(spec.source.secret)
        case _:
            assert_never(spec.source)
    if spec.target.auth is not None:
        values.append(spec.target.auth.client_secret)
    return [value.get_secret_value() for value in values if value.get_secret_value()]


if __name__ == "__main__":
    sys.exit(main())
