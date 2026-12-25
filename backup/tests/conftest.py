"""Runs the service's command as compose does: in its own image, with the folders it mounts
there, against a PostgreSQL made by the stack's init script (compose.yaml)."""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Generator, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import IO

import pytest

from backup.restore import RESTORED
from backup.settings import DESTINATION, INSTALL, POSTGRES, RUSTFS, WORK

RECOVERY_PASSWORD = "the-recovery-password"
# The control plane's database, with only the tables of the backup history. One for each run of the
# tests: several at once do not meet.
DATABASE = f"history_{uuid.uuid4().hex}"
TABLES = Path(__file__).parent / "tables.sql"
SERVER = Path("/usr/lib/postgresql/17/bin")


@dataclass
class Service:
    process: subprocess.Popen[str]
    _log: Path
    # How much of the log `wait_for` has passed.
    _read: int = 0

    def log(self) -> str:
        return self._log.read_text(encoding="utf-8")

    def wait_for(self, text: str) -> None:
        """Until it says this, after what was waited for before."""
        wait_until(lambda: text in self.log()[self._read :] or self.process.poll() is not None)
        found = self.log().find(text, self._read)
        assert found >= 0, self.log()
        self._read = found + len(text)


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
    # What the service does otherwise than in the stack: its constants, such as
    # {"restic.LOOK_AGAIN": "0.1"}.
    changes: dict[str, str] = field(default_factory=dict)

    # --- The commands ---

    def start(
        self, *command: str, stdout: int | IO[str] = subprocess.PIPE, **options
    ) -> subprocess.Popen[str]:
        changes = dict(self.changes)
        if self.patience is not None:
            patience = f"restic.Patience(10, {self.patience})"
            changes |= {"restic.QUESTION": patience, "restic.TRANSFER": patience}
        program = ["backup"]
        if changes:
            lines = [
                "from datetime import datetime",
                "from pathlib import Path",
                "from backup import clock, history, main, restic, service",
                *(f"{name} = {value}" for name, value in changes.items()),
                "raise SystemExit(main.main())",
            ]
            program = [sys.executable, "-c", "\n".join(lines)]
        return subprocess.Popen(
            [*program, *command],
            env=os.environ | self.env,
            stdout=stdout,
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

    def back_up(self, day: str = "") -> str:
        """`day`: as if on this one, such as 2026-03-02. Of the backups of one day, only the
        newest stays."""
        if day:
            self.set_clock(f"{day}T02:00")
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

    # --- The service by itself, with a set clock ---

    def set_clock(self, time: str) -> None:
        """For all commands from now on, those that run too. In UTC."""
        file = self.shims / "clock"
        new = file.with_suffix(".new")
        new.write_text(datetime.fromisoformat(f"{time}+00:00").isoformat())
        new.replace(file)
        self.changes |= {
            "clock.now": f"lambda: datetime.fromisoformat(Path('{file}').read_text())",
            "service.EVERY": "0.05",
        }

    @contextmanager
    def service(self) -> Generator[Service]:
        """Runs `serve`, and stops it as `docker stop` does."""
        log = self.shims / "service.log"
        with log.open("w") as output:
            process = self.start("serve", stdout=output)
            try:
                yield Service(process, log)
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=10)

    # --- The backup history, as the control plane reads and writes it ---

    def history(self, run: Callable[..., str] | None = None) -> list[dict]:
        """The items, the newest first. `run`: runs SQL on another PostgreSQL."""
        rows = (run or sql)(
            "SELECT coalesce(json_agg(item ORDER BY created_at DESC, id DESC), '[]') "
            "FROM backup_history AS item",
            database=DATABASE,
        )
        return json.loads(rows)

    def state(self) -> dict:
        """What the service says of itself."""
        return json.loads(
            sql("SELECT coalesce((SELECT to_json(s) FROM backup_service AS s), '{}')", DATABASE)
        )

    def ask(self, kind: str, reads: str | None = None) -> str:
        """Adds a request, as the control plane does. Gives its id."""
        id = str(uuid.uuid7())
        sql(
            "INSERT INTO backup_history (id, kind, reads, status, cause) VALUES "
            f"('{id}', '{kind}', {f"'{reads}'" if reads else 'NULL'}, 'queued', 'person')",
            DATABASE,
        )
        return id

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


@pytest.fixture(scope="session")
def tables() -> Iterator[None]:
    sql(f"CREATE DATABASE {DATABASE}")
    try:
        # Whom the history names.
        sql("CREATE TABLE users (id uuid PRIMARY KEY)", DATABASE)
        sql(TABLES.read_text(encoding="utf-8"), DATABASE)
        yield
    finally:
        sql(f"DROP DATABASE {DATABASE} WITH (FORCE)")


@pytest.fixture
def platform(tmp_path: Path, tables: None) -> Iterator[Platform]:
    """A small platform, with nothing at the destination."""
    sql("TRUNCATE backup_history, backup_service", DATABASE)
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
        "PGDATABASE": DATABASE,
    }
    yield Platform(shims, tmp_path / "restored", env)


@contextmanager
def postgres_on(data: Path) -> Generator[Callable[..., str]]:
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
        yield lambda statement, database="ternakdata": psql(
            statement, f"host=/tmp port=5433 user=postgres dbname={database}", ""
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
