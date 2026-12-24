"""Copies PostgreSQL whole, all databases at one moment, as the role `backup`."""

import subprocess
from pathlib import Path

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


def _run(failure: str, command: list[str]) -> str:
    done = subprocess.run(command, capture_output=True, encoding="utf-8", check=False)
    if done.returncode != 0:
        raise BackupError(f"{failure}. {done.stderr.strip()}")
    return done.stdout.strip()
