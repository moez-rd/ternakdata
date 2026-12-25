"""Runs the service's command as compose does: in its own image, with the folders it mounts
there, against a PostgreSQL made by the stack's init script (compose.yaml)."""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from backup.restore import RESTORED
from backup.settings import DESTINATION, INSTALL, POSTGRES, RUSTFS, WORK

RECOVERY_PASSWORD = "the-recovery-password"
SERVER = Path("/usr/lib/postgresql/17/bin")


@dataclass
class Platform:
    """The platform to back up: RustFS's files, PostgreSQL and the install folder."""

    # Holds the programs that stand in front of the real ones (see `shim`).
    shims: Path
    restored: Path
    env: dict[str, str] = field(default_factory=dict)
    # As messages name it, and as restic does.
    destination: str = os.environ["BACKUP_FOLDER"]
    repository: str = str(DESTINATION)
    # Seconds that a command waits for a destination that fails. None: as in the service.
    patience: int | None = None

    # --- The commands ---

    def start(self, *command: str, **options) -> subprocess.Popen[str]:
        program = ["backup"]
        if self.patience is not None:
            hurry = (
                "from backup import main, restic; "
                f"restic.QUESTION = restic.TRANSFER = restic.Patience(10, {self.patience}); "
                "raise SystemExit(main.main())"
            )
            program = [sys.executable, "-c", hurry]
        return subprocess.Popen(
            [*program, *command],
            env=os.environ | self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            # A group of its own, to kill it with all it started, as Docker does.
            start_new_session=True,
            **options,
        )

    def run(self, *command: str, **options) -> tuple[int, str]:
        """The exit code and the output."""
        process = self.start(*command, **options)
        output, _ = process.communicate(timeout=120)
        return process.returncode, output

    def back_up(self) -> str:
        code, output = self.run("now")
        assert code == 0, output
        return output

    def listed(self, **options) -> list[list[str]]:
        """The rows of `list`: time, version, installation and size."""
        code, output = self.run("list", **options)
        assert code == 0, output
        lines = output.splitlines()
        if lines == [f"No backups in {self.destination} yet"]:
            return []
        assert lines[0].split() == ["TIME", "VERSION", "INSTALLATION", "SIZE"]
        return [re.split("  +", line) for line in lines[1:]]

    # --- What happens while a backup runs ---

    def shim(self, program: str, before: str = "", after: str = "", when: str = "*") -> None:
        """Runs shell commands before and after a program of the service, each time its
        arguments match `when`."""
        path = self.shims / program
        # In its place when nothing comes after, so that a signal reaches it.
        run = shutil.which(program) if after else f"exec {shutil.which(program)}"
        path.write_text(
            f"""#!/bin/sh
case "$*" in {when}) match=1 ;; *) match= ;; esac
if [ "$match" ]; then :; {before}
fi
{run} "$@"
code=$?
if [ "$match" ]; then :; {after}
fi
exit $code
""",
            encoding="utf-8",
        )
        path.chmod(0o755)

    def pause(self, name: str) -> str:
        """Shell commands that hold a backup until `resume(name)`."""
        here, go = (self.shims / f"{name}.{state}" for state in ("here", "go"))
        return f"touch '{here}'; until [ -e '{go}' ]; do sleep 0.02; done"

    def wait_for(self, name: str) -> None:
        wait_until((self.shims / f"{name}.here").exists)

    def resume(self, name: str) -> None:
        (self.shims / f"{name}.go").touch()

    # --- What a backup holds ---

    def restore(self) -> Path:
        """Takes the newest backup out of the destination without the service, into a folder:
        the first copy of the files, then the others over it."""
        shutil.rmtree(self.restored, ignore_errors=True)
        parts: dict[str, dict[str, str]] = {}
        newest = ""
        for snapshot in json.loads(self._restic("snapshots", "--json")):
            tags = dict(tag.split(":", 1) for tag in snapshot["tags"])
            parts.setdefault(tags["backup"], {})[tags["part"]] = snapshot["id"]
            if tags["part"] == "settings":
                newest = tags["backup"]
        for part in ("files-1", "files-2", "files-3", "postgres", "settings"):
            self._restic("restore", parts[newest][part], "--target", str(self.restored))
        return self.restored

    def _restic(self, *command: str) -> str:
        return subprocess.run(
            ["restic", "--repo", self.repository, "--quiet", *command],
            env=os.environ | self.env | {"RESTIC_PASSWORD": RECOVERY_PASSWORD},
            check=True,
            capture_output=True,
            text=True,
        ).stdout


def sql(statement: str, database: str = "ternakdata") -> str:
    """Runs SQL as the superuser of the platform's PostgreSQL."""
    return psql(
        statement,
        f"host={os.environ['PGHOST']} user=postgres dbname={database}",
        os.environ["POSTGRES_PASSWORD"],
    )


def psql(statement: str, connection: str, password: str) -> str:
    done = subprocess.run(
        ["psql", "-XAt", "-v", "ON_ERROR_STOP=1", "-c", statement, connection],
        env=os.environ | {"PGPASSWORD": password},
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def wait_until(condition: Callable[[], bool], seconds: float = 60) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "waited too long"
        time.sleep(0.02)


def write(path: Path, content: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode() if isinstance(content, str) else content)


def empty(*folders: Path) -> None:
    for folder in folders:
        for entry in folder.iterdir():
            shutil.rmtree(entry) if entry.is_dir() else entry.unlink()


def folder_size(path: Path) -> int:
    return sum(file.stat().st_size for file in path.rglob("*") if file.is_file())


@pytest.fixture
def platform(tmp_path: Path) -> Iterator[Platform]:
    """A small platform, with nothing at the destination."""
    empty(RUSTFS, INSTALL, DESTINATION, WORK, POSTGRES)
    shutil.rmtree(RESTORED, ignore_errors=True)
    write(RUSTFS / ".rustfs.sys" / "format.json", "{}")
    write(RUSTFS / "bucket" / "orders.parquet", "the orders")
    write(INSTALL / ".env", "SECRETS_ENCRYPTION_KEY=the-encryption-key\n")
    write(INSTALL / "compose.yaml", "name: ternakdata\n")

    shims = tmp_path / "shims"
    shims.mkdir()
    env = {
        "PATH": f"{shims}:{os.environ['PATH']}",
        "RESTIC_PASSWORD": RECOVERY_PASSWORD,
        "TERNAKDATA_VERSION": "local",
    }
    yield Platform(shims, tmp_path / "restored", env)


@contextmanager
def postgres_on(data: Path) -> Generator[Callable[[str], str]]:
    """Starts a PostgreSQL on a data folder, as the postgres image does: it first gives the
    files to its own user. Runs SQL there."""

    def pg_ctl(*command: str) -> None:
        subprocess.run(
            [SERVER / "pg_ctl", "-D", data, *command], user="postgres", cwd="/tmp", check=True
        )

    subprocess.run(["chown", "-R", "postgres", str(data)], check=True)
    for folder in data.parents:
        folder.chmod(folder.stat().st_mode | 0o111)
    options = "-c port=5433 -c listen_addresses='' -c unix_socket_directories=/tmp"
    pg_ctl("-o", options, "-l", "/tmp/postgres.log", "-w", "start")
    try:
        yield lambda statement: psql(
            statement, "host=/tmp port=5433 user=postgres dbname=ternakdata", ""
        )
    finally:
        pg_ctl("-m", "immediate", "stop")


@pytest.fixture
def restored_postgres(platform: Platform) -> Iterator[Callable[[str], str]]:
    """Runs SQL on a PostgreSQL started from the copy in the newest backup, which is taken out
    at the first call."""
    with ExitStack() as started:
        run: Callable[[str], str] | None = None

        def first(statement: str) -> str:
            nonlocal run
            if run is None:
                run = started.enter_context(postgres_on(platform.restore() / "postgres"))
            return run(statement)

        yield first
