"""Entry point: reads a RunSpec from stdin, runs it, writes a RunResult to stdout.

    dlt-runner < spec.json

stdout carries only the result, as one JSON line, so the caller can read it whatever
dlt logs: logs go to stderr. The exit code is 0 when the run succeeded, 1 when it
failed (the result says why) and 2 when the spec itself is not valid.
"""

import logging
import re
import sys

from pydantic import ValidationError

from dlt_runner.spec import IngestResult, RunResult, RunSpec, parse_spec

logger = logging.getLogger("dlt_runner")

# A JWT, such as a run token renewed during the run, which the spec does not hold.
JWT = re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+")


def main() -> int:
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    try:
        spec = parse_spec(sys.stdin.read())
    except ValidationError as exc:
        # Pydantic's message shows the bad values, which may be secrets: only say where.
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
        return _finish(RunResult(status="failed", error=f"Invalid run spec: {fields}"), 2)

    # Imported here: dlt and its dependencies take a while to load, and a bad spec
    # should not wait for them.
    from dlt_runner.ingest import ingest

    try:
        tables = ingest(spec)
    except Exception as exc:
        logger.exception("run failed")
        return _finish(RunResult(status="failed", error=safe_message(exc, spec)), 1)
    return _finish(RunResult(status="succeeded", result=IngestResult(tables=tables)), 0)


def _finish(result: RunResult, code: int) -> int:
    print(result.model_dump_json(), flush=True)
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
    message = f"{type(error).__name__}: {lines[0]}" if lines else type(error).__name__
    for secret in _secrets(spec):
        message = message.replace(secret, "***")
    return JWT.sub("***", message)


def _secrets(spec: RunSpec) -> list[str]:
    storage = spec.storage
    values = [storage.secret_key, storage.session_token, spec.secret, spec.target.auth.token]
    return [value.get_secret_value() for value in values if value and value.get_secret_value()]


if __name__ == "__main__":
    sys.exit(main())
