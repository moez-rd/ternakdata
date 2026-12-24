"""Runs restic, which encrypts, stores and finds what a backup holds.

Its repository is the destination: each `backup` adds a snapshot to it, and stores only the
data that no earlier snapshot has."""

import json
import os
import subprocess
import tempfile
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from backup.output import say, size
from backup.settings import WORK, BackupError

# restic's exit codes (https://restic.readthedocs.io/en/v0.20.0/075_scripting.html#exit-codes).
SOME_FILES_NOT_READ = 3
NO_REPOSITORY = 10
WRONG_PASSWORD = 12

# restic takes the last snapshot of the same host and folder as the one to compare with, but
# every container has a name of its own.
HOST = "ternakdata"


class ResticError(BackupError):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Stored:
    # All that was read, and what of it was new and sent, compressed.
    bytes: int
    sent: int


@dataclass(frozen=True)
class Snapshot:
    time: datetime
    tags: list[str]
    bytes: int


@dataclass(frozen=True)
class Restic:
    repository: str

    def exists(self) -> bool:
        """Whether there is a repository. A wrong password is a ResticError."""
        try:
            self._run("cat", "config", "--no-lock")
        except ResticError as error:
            if error.code == NO_REPOSITORY:
                return False
            raise
        return True

    def init(self) -> None:
        self._run("init")

    def snapshots(self) -> list[Snapshot]:
        found = json.loads(self._run("snapshots", "--no-lock"))
        return [
            Snapshot(
                time=datetime.fromisoformat(snapshot["time"]),
                tags=snapshot.get("tags") or [],
                bytes=snapshot.get("summary", {}).get("total_bytes_processed", 0),
            )
            for snapshot in found
        ]

    def backup(
        self,
        targets: Sequence[str],
        *,
        folder: Path,
        tags: Sequence[str],
        time: datetime | None = None,
        exclude: Path | None = None,
        in_use: bool = False,
    ) -> Stored:
        """Stores files and folders, named from `folder`, as one snapshot.

        `in_use`: other programs change the files meanwhile, so some may be gone by the time
        restic reads them. Any other file that cannot be read is an error."""
        command = ["backup", *targets, "--host", HOST]
        for tag in tags:
            command += ["--tag", tag]
        if time is not None:
            command += ["--time", time.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")]
        if exclude is not None:
            command += ["--exclude", str(exclude)]

        summary = None
        with (
            tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as stderr,
            subprocess.Popen(
                ["restic", "--json", *command],
                env=self._environment(),
                cwd=folder,
                stdout=subprocess.PIPE,
                stderr=stderr,
                encoding="utf-8",
                errors="replace",
            ) as process,
        ):
            assert process.stdout is not None
            try:
                for message in _messages(process.stdout):
                    if message["message_type"] == "status" and message.get("total_bytes"):
                        done = message.get("bytes_done", 0)
                        say(f"  {size(done)} of {size(message['total_bytes'])}")
                    elif message["message_type"] == "summary":
                        summary = message
            except BaseException:
                process.terminate()
                raise
            code = process.wait()
            stderr.seek(0)
            errors = stderr.read()

        if code == SOME_FILES_NOT_READ:
            _check_unread(errors, in_use=in_use)
        elif code != 0:
            raise ResticError(code, _reason(errors))
        if summary is None:
            raise ResticError(code, "restic did not say what it stored")
        return Stored(bytes=summary["total_bytes_processed"], sent=summary["data_added_packed"])

    def _run(self, *command: str) -> str:
        done = subprocess.run(
            ["restic", "--json", *command],
            env=self._environment(),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if done.returncode != 0:
            raise ResticError(done.returncode, _reason(done.stderr))
        return done.stdout

    def _environment(self) -> dict[str, str]:
        return os.environ | {
            "RESTIC_REPOSITORY": self.repository,
            "RESTIC_CACHE_DIR": str(WORK / "cache"),
            # How often `backup` says how far it is: every ten seconds.
            "RESTIC_PROGRESS_FPS": "0.1",
            # --time is in the local time zone.
            "TZ": "UTC",
        }


def _messages(lines: Iterable[str]) -> Iterator[dict]:
    """restic's messages, one JSON object a line. Skips lines that are none."""
    for line in lines:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if isinstance(message, dict) and "message_type" in message:
            yield message


def _reason(errors: str) -> str:
    """Why restic stopped: its last message, or all it wrote when that is none of its own."""
    reasons = [
        message["message"]
        for message in _messages(errors.splitlines())
        if message["message_type"] == "exit_error"
    ]
    return (reasons[-1] if reasons else errors).strip().removeprefix("Fatal: ")


def _check_unread(errors: str, *, in_use: bool) -> None:
    """Raises unless every file that restic could not read is one that is gone."""
    unread = [
        message
        for message in _messages(errors.splitlines())
        # Errors of the scan, which only counts, come back when the file is read.
        if message["message_type"] == "error" and message["during"] == "archival"
    ]
    real = [
        message
        for message in unread
        if not (in_use and "no such file or directory" in message["error"]["message"])
    ]
    if unread and not real:
        return
    if not real:
        raise ResticError(SOME_FILES_NOT_READ, _reason(errors))
    first = f"{real[0]['item']} ({real[0]['error']['message']})"
    others = f" and {len(real) - 1} more" if len(real) > 1 else ""
    raise ResticError(SOME_FILES_NOT_READ, f"Could not read {first}{others}")
