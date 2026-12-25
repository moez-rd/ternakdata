"""Makes a backup, and finds those that are complete.

A backup is several snapshots of one repository. Their tags say which backup they belong to
(`backup:<id>`), which part of it they are (`part:<part>`) and which installation made it
(`installation:<id>`):

files-1, files-2, files-3
    `/rustfs`, copied three times. A restore puts them together, in this order.
postgres
    `/postgres`, a data folder.
settings
    `/install` (.env and the compose files) and `/manifest.json`. Also tagged
    `version:<version>`. Its time is the moment the data is from.

The settings are stored last: a backup without them stopped halfway, and does not count.

What is removed, and when, is in retention.py, and how they are read again, in checks.py."""

import fcntl
import json
import platform
import secrets
import shutil
import time
from collections import defaultdict
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

from backup import clock, install, postgres
from backup.destination import Destination
from backup.output import say, size
from backup.restic import Snapshot, Stored
from backup.settings import RUSTFS, WORK, BackupError, PlatformSettings

FILES = ("files-1", "files-2", "files-3")
POSTGRES = "postgres"
SETTINGS = "settings"
PARTS = {*FILES, POSTGRES, SETTINGS}


@dataclass(frozen=True)
class Backup:
    id: str
    # The moment the data is from: what was changed later may be missing.
    time: datetime
    version: str
    installation: str
    # The snapshot of each part.
    parts: dict[str, str]
    # What a restore brings back.
    bytes: int


class AnotherRuns(BackupError):
    """Another backup or check of this installation is running."""


def make(
    destination: Destination, settings: PlatformSettings, id: str, step: Callable[[str], None]
) -> int:
    """Copies the whole platform while it runs. Gives the bytes that a restore brings back. `id`: a
    new one, for the backup. `step` is told what is done next, and may neither fail nor wait.
    Call it `alone`.

    Tables in PostgreSQL point at files of RustFS, which runs make and delete meanwhile. So
    the files are copied before PostgreSQL, for those deleted since, and after it, for those
    made since. The first copy may take hours. The second makes the time that matters short:
    a table can break only when its files are both made and deleted between the second copy and
    the last. So nothing may come between those, and whatever can fail is tried before."""
    with _empty_folder(WORK / "copy") as work:
        say(f"Backing up to {destination.name}")
        if not (RUSTFS / ".rustfs.sys").is_dir():
            raise BackupError("RustFS has no files yet. Start Ternakdata first.")
        install.copy(settings, work / "install")
        postgres_version = postgres.version()
        restic = destination.open()

        tags = [f"backup:{id}", f"installation:{installation()}"]
        stored: dict[str, Stored] = {}

        def copy_files(part: str) -> None:
            stored[part] = restic.backup(
                [RUSTFS.name],
                folder=RUSTFS.parent,
                tags=[*tags, f"part:{part}"],
                # What RustFS deleted or did not finish.
                exclude=RUSTFS / ".rustfs.sys" / "tmp",
                in_use=True,
            )

        step("Copying the files (1 of 3)")
        copy_files(FILES[0])
        step("Copying the files again (2 of 3)")
        copy_files(FILES[1])
        moment = clock.now().replace(microsecond=0)
        step("Copying PostgreSQL")
        postgres.copy(work / "postgres")
        step("Copying the files again (3 of 3)")
        copy_files(FILES[2])

        step("Checking and storing the copy of PostgreSQL")
        postgres.verify(work / "postgres")
        stored[POSTGRES] = restic.backup(
            ["postgres"], folder=work, tags=[*tags, f"part:{POSTGRES}"]
        )

        step("Storing .env, the compose files and the manifest")
        manifest = {
            "time": moment.isoformat(),
            "ternakdata_version": settings.version,
            "architecture": architecture(),
            "postgres_version": postgres_version,
            "rustfs_version": settings.rustfs_image.rpartition(":")[2],
        }
        (work / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        stored[SETTINGS] = restic.backup(
            ["install", "manifest.json"],
            folder=work,
            tags=[*tags, f"part:{SETTINGS}", f"version:{settings.version}"],
            time=moment,
        )

        total = sum(stored[part].bytes for part in (FILES[-1], POSTGRES, SETTINGS))
        sent = sum(part.sent for part in stored.values())
        amount = f"{size(total)}, of which {size(sent)} was new"
        say(f"The backup of {show(moment)} is complete: {amount}")
        return total


def complete(snapshots: list[Snapshot]) -> list[Backup]:
    """The backups that have all their parts, the newest first."""
    backups: dict[str, dict[str, Snapshot]] = defaultdict(dict)
    for snapshot in snapshots:
        tags = _tags(snapshot)
        if tags.keys() >= {"backup", "installation", "part"}:
            backups[tags["backup"]][tags["part"]] = snapshot
    found = [
        Backup(
            id=id,
            time=parts[SETTINGS].time,
            version=_tags(parts[SETTINGS])["version"],
            installation=_tags(parts[SETTINGS])["installation"],
            parts={part: snapshot.id for part, snapshot in parts.items()},
            bytes=sum(parts[part].bytes for part in (FILES[-1], POSTGRES, SETTINGS)),
        )
        for id, parts in backups.items()
        if parts.keys() >= PARTS
    ]
    return sorted(found, key=lambda backup: backup.time, reverse=True)


def unfinished(snapshots: list[Snapshot], installation: str) -> list[str]:
    """The snapshots that backups of this installation left which stopped halfway. Call it
    `alone`: one that still runs looks the same."""
    whole = {backup.id for backup in complete(snapshots)}
    return [
        snapshot.id
        for snapshot in snapshots
        if (tags := _tags(snapshot)).get("installation") == installation
        and "backup" in tags
        and tags["backup"] not in whole
    ]


def show(time: datetime) -> str:
    return time.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def architecture() -> str:
    """The kind of processor, as Docker names it."""
    machine = platform.machine()
    return {"x86_64": "amd64", "aarch64": "arm64"}.get(machine, machine)


def installation() -> str:
    """The id of this installation, which tells its backups from those that another keeps in the
    same place. Made here, in the service's own volume, which no backup holds: so a restored
    installation has a new one."""
    file = WORK / "installation"
    if not file.is_file() or not file.read_text(encoding="utf-8"):
        file.write_text(secrets.token_hex(4), encoding="utf-8")
    return file.read_text(encoding="utf-8")


def _tags(snapshot: Snapshot) -> dict[str, str]:
    """{"part": "postgres"} for the tag part:postgres."""
    return {key: value for key, _, value in (tag.partition(":") for tag in snapshot.tags)}


@contextmanager
def alone() -> Generator[None]:
    """One backup or check at a time, in any container of this installation. The kernel drops the
    lock when its process ends, however it ends."""
    with (WORK / "lock").open("w") as lock:
        # Once more after a moment: `one_runs` may just be looking.
        if not _locks(lock):
            time.sleep(0.1)
            if not _locks(lock):
                raise AnotherRuns("A backup or a check is running. Try again when it is done.")
        yield


def one_runs() -> bool:
    """Whether a backup or a check of this installation runs, in any container."""
    with (WORK / "lock").open("w") as lock:
        return not _locks(lock)


def _locks(lock: IO[str]) -> bool:
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


@contextmanager
def _empty_folder(path: Path) -> Generator[Path]:
    """What a backup copies is not encrypted yet: it is removed at the end, and what a killed
    backup left is removed by the next one."""
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir(mode=0o700)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)
