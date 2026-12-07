"""JobRunner that starts a runner (one of the repository's runners/ projects) as a
process for every run: the spec goes in on stdin, the result comes back as a JSON line
on stdout.
"""

import json
import logging
import subprocess
from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Any

import anyio

from control_plane.ports import NodeResult, RunOutcome, TableRows

logger = logging.getLogger(__name__)


class ProcessRunner:
    def __init__(self, command: Sequence[str], timeout: timedelta) -> None:
        self.command = list(command)
        self.timeout = timeout

    async def run(self, spec: Mapping[str, Any]) -> RunOutcome:
        # In a thread rather than with asyncio's subprocesses: on Windows those need the
        # Proactor event loop, which uvicorn does not use when it reloads.
        return await anyio.to_thread.run_sync(self._run, json.dumps(spec), abandon_on_cancel=True)

    def _run(self, spec: str) -> RunOutcome:
        try:
            done = subprocess.run(
                self.command,
                input=spec,
                # stdout carries the result; the runner's logs (stderr) go to ours.
                stdout=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                timeout=self.timeout.total_seconds(),
                check=False,
            )
        except subprocess.TimeoutExpired:
            return _failed(f"The run took longer than {self.timeout} and was stopped")
        except OSError as exc:
            return _failed(f"The runner could not be started ({self.command[0]}): {exc.strerror}")

        result = _result(done.stdout)
        if result is None:
            logger.error("Runner exited with code %s and no result", done.returncode)
            return _failed(f"The runner stopped without a result (exit code {done.returncode})")
        return result


def _result(stdout: str) -> RunOutcome | None:
    """The RunResult line: the last line of stdout, if it is one."""
    lines = stdout.strip().splitlines()
    if not lines:
        return None
    try:
        result = json.loads(lines[-1])
        if result["status"] not in ("succeeded", "failed"):
            return None
        return RunOutcome(
            status=result["status"],
            # Each runner reports what it did: tables (ingest), or a commit and nodes (dbt).
            tables=tuple(TableRows(t["name"], int(t["rows"])) for t in result.get("tables", [])),
            commit=result.get("commit"),
            nodes=tuple(_node(n) for n in result.get("nodes", [])),
            error=result.get("error"),
        )
    except ValueError, KeyError, TypeError:
        return None


def _failed(error: str) -> RunOutcome:
    return RunOutcome(status="failed", error=error)


def _node(node: dict[str, Any]) -> NodeResult:
    status = node["status"]
    if status not in ("success", "warn", "error", "skipped"):
        raise ValueError(f"unknown node status {status}")
    return NodeResult(
        name=str(node["name"]),
        kind=str(node["kind"]),
        status=status,
        seconds=float(node["seconds"]),
        message=node.get("message"),
        relation=node.get("relation"),
    )
