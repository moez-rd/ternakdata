"""Copies PostgreSQL whole, all databases at one moment, and asks it for the backup history, as
the role `backup`."""

import os
import subprocess
from pathlib import Path
from typing import Any

from backup.settings import BackupError


def version() -> str:
    """The server's version, such as 17.12. Asked over a replication connection, as the copy is
    made, so an answer means that the copy can start."""
    answer = _run(
        "PostgreSQL cannot be reached",
        ["psql", "-wXAt", "-c", "SHOW server_version", "replication=true"],
    )
    return answer.split()[0]


def copy(target: Path) -> None:
    """Copies the running server into a new folder, with the log that makes the copy whole."""
    _run(
        "PostgreSQL could not be copied",
        # A checkpoint now, not over minutes, and no wait for the disk: files are deleted
        # meanwhile, and `verify` reads the whole copy before it counts.
        [
            "pg_basebackup",
            "-w",
            "--checkpoint=fast",
            "--no-sync",
            "-X",
            "stream",
            "-D",
            str(target),
        ],
    )


def verify(copy: Path) -> None:
    """Checks every file of a copy against the server's list of checksums, and its log."""
    _run("The copy of PostgreSQL is damaged", ["pg_verifybackup", "-q", str(copy)])


# How long PostgreSQL may take to answer a statement of the history, in seconds: a backup waits.
ANSWER = 10


def query(statement: str) -> str:
    """Runs a statement in the control plane's database (PGDATABASE)."""
    return _run(
        "PostgreSQL did not take it",
        ["psql", "-wXAtq", "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=terse", "-f", "-"],
        input=statement,
        env=os.environ
        | {
            "PGCLIENTENCODING": "UTF8",
            "PGCONNECT_TIMEOUT": "5",
            "PGOPTIONS": f"-c statement_timeout={ANSWER}s",
        },
        # Also when the server is gone without a word.
        timeout=2 * ANSWER,
    )


def _run(failure: str, command: list[str], **options: Any) -> str:
    try:
        done = subprocess.run(
            command, capture_output=True, encoding="utf-8", check=False, **options
        )
    except subprocess.TimeoutExpired as error:
        raise BackupError(f"{failure} in {error.timeout} seconds.") from error
    if done.returncode != 0:
        raise BackupError(f"{failure}. {done.stderr.strip()}")
    return done.stdout.strip()
