"""Entry point: reads a RunSpec from stdin, runs it, writes a RunResult to stdout.

    dbt-runner < spec.json
    dbt-runner --print-schema   # the RunSpec's JSON Schema (spec.schema.json)

stdout carries only the result, as one JSON line, so the caller can read it whatever
dbt prints: dbt's output, which it writes to stdout, goes to stderr. The exit code is 0
when the run succeeded, 1 when it failed (the result says why) and 2 when the spec
itself is not valid.
"""

import json
import logging
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import TextIO

from pydantic import ValidationError

from dbt_runner.spec import DbtResult, NodeResult, RunResult, RunSpec

logger = logging.getLogger("dbt_runner")

# A JWT, such as a run token renewed during the run, which the spec does not hold.
JWT = re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+")


def main() -> int:
    if sys.argv[1:] == ["--print-schema"]:
        # The spec's JSON Schema: the control plane's tests check what it sends against it.
        print(json.dumps(RunSpec.model_json_schema(), indent=2))
        return 0
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    # From here on, whatever writes to stdout (dbt does) writes to stderr instead.
    result_out = _take_stdout()
    try:
        spec = RunSpec.model_validate_json(sys.stdin.read())
    except ValidationError as exc:
        # Pydantic's message shows the bad values, which may be secrets: only say where.
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
        return _finish(
            result_out, RunResult(status="failed", error=f"Invalid run spec: {fields}"), 2
        )

    result = run(spec)
    return _finish(result_out, result, 0 if result.status == "succeeded" else 1)


def run(spec: RunSpec) -> RunResult:
    # Imported here: dbt takes a while to load, and a bad spec should not wait for it.
    from dbt_runner.git import GitError, checkout, project_dir
    from dbt_runner.transform import DbtFailed, run_dbt

    # Git leaves read-only files behind on Windows, which cleanup may fail on: ignored.
    with tempfile.TemporaryDirectory(prefix="ternakdata-dbt-", ignore_cleanup_errors=True) as tmp:
        workdir = Path(tmp)
        commit = None
        try:
            logger.info("checking out %s at %s", spec.code.url, spec.code.ref)
            commit = checkout(spec.code, workdir / "repo")
            project = project_dir(workdir / "repo", spec.project_dir)
            logger.info("running dbt %s on commit %s", " ".join(spec.dbt_args()), commit)
            succeeded, nodes = run_dbt(spec, project, workdir)
        except (GitError, DbtFailed) as exc:
            return _failed(spec, str(exc), commit)
        except Exception as exc:
            logger.exception("run failed")
            return _failed(spec, f"{type(exc).__name__}: {_first_line(exc)}", commit)

    if succeeded:
        return RunResult(status="succeeded", result=DbtResult(commit=commit, nodes=nodes))
    return RunResult(
        status="failed",
        result=DbtResult(commit=commit, nodes=nodes),
        error=_summary(nodes, spec),
    )


def _summary(nodes: list[NodeResult], spec: RunSpec) -> str:
    bad = [node for node in nodes if node.status == "error"]
    if not bad:
        return f"dbt {spec.command} failed"
    names = ", ".join(f"{node.name} ({node.kind})" for node in bad[:5])
    more = f" and {len(bad) - 5} more" if len(bad) > 5 else ""
    return _scrub(f"{len(bad)} of {len(nodes)} failed: {names}{more}", spec)


def _failed(spec: RunSpec, error: str, commit: str | None) -> RunResult:
    return RunResult(status="failed", result=DbtResult(commit=commit), error=_scrub(error, spec))


def _first_line(error: BaseException) -> str:
    lines = str(error).strip().splitlines()
    return lines[0] if lines else ""


def _scrub(message: str, spec: RunSpec) -> str:
    """The message without any secret from the spec."""
    secrets = [spec.code.token] if spec.code.token is not None else []
    secrets += [catalog.auth.token for catalog in spec.spark.catalogs]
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


def _finish(out: TextIO, result: RunResult, code: int) -> int:
    out.write(result.model_dump_json() + "\n")
    out.flush()
    return code


if __name__ == "__main__":
    sys.exit(main())
