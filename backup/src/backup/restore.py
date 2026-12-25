"""Puts a backup back, on a server without Ternakdata. What scripts/restore.sh and restore.ps1
do with Docker, they decide from what these commands say:

1. `list` shows the backups.
2. `look` says of one of them what the script needs to know, when it can be restored here.
3. `install` writes its .env and compose files to `/restored`, fit for this server.
4. `data` puts back the files, then PostgreSQL. It runs as compose's service `restore`, which
   alone has the two volumes, and the rights to give files their owners."""

import json
import os
import re
import shutil
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from backup import backups, env_file
from backup.backups import FILES, Backup
from backup.destination import Destination
from backup.output import say, size
from backup.restic import Restic
from backup.settings import DOCS, POSTGRES, RUSTFS, BackupError, DestinationSettings

# Where `install` leaves its files, for the script to copy out of the container.
RESTORED = Path("/restored")
# Compose starts nothing from a folder without .env: the script gives it its name once all data
# is back.
UNFINISHED_ENV = ".env.restoring"

NEWEST = "newest"

# In a compose file: the project's name, a value with or without a name in .env, and a port that
# a service publishes, such as - "127.0.0.1:${POSTGRES_PORT:-5432}:5432".
PROJECT = re.compile(r"^name:\s*[\"']?([\w-]+)", re.MULTILINE)
VALUE = r"\$\{\w+(?::?-[^}]*)?\}|[\d.]+"
NAMED = re.compile(r"\$\{(?P<name>\w+)(?::?-(?P<default>[^}]*))?\}")
PUBLISHED = re.compile(
    rf"^\s*-\s*[\"']?(?:(?P<address>{VALUE}):)?(?P<port>{VALUE}):\d+(?:/tcp)?[\"']?\s*(?:#.*)?$",
    re.MULTILINE,
)


def existing(destination: Destination) -> tuple[Restic, list[Backup]]:
    """The backups, of which there must be one, the newest first."""
    restic = destination.existing()
    found = backups.complete(restic.snapshots())
    if not found:
        raise BackupError(f"{destination.name} holds no complete backup.")
    return restic, found


def look(destination: Destination, choice: str) -> None:
    """Says what a restore needs to know of the backup, a line each: `<what> <value>`. `choice` is
    its time as `list` shows it, or `newest`. Refuses what cannot be restored on this machine."""
    restic, found = existing(destination)
    backup = next((b for b in found if choice in (NEWEST, backups.show(b.time))), None)
    if backup is None:
        raise BackupError(f"{destination.name} holds no backup of {choice}.")
    with _settings(restic, backup) as folder:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        env = env_file.read((folder / "install" / ".env").read_text(encoding="utf-8"))
        # All other files are compose files.
        compose = "\n".join(
            file.read_text(encoding="utf-8")
            for file in sorted((folder / "install").rglob("*"))
            if file.is_file() and file.name != ".env"
        )

    here = backups.architecture()
    if manifest["architecture"] != here:
        raise BackupError(
            f"The backup is of a server with another kind of processor "
            f"({manifest['architecture']}). It cannot be restored on this one ({here})."
        )
    # What the container writes is on the disk that holds the volumes.
    free = shutil.disk_usage("/").free
    if free < backup.bytes:
        raise BackupError(
            f"The backup needs {size(backup.bytes)} on the disk that holds Docker's data, which "
            f"has {size(free)} free."
        )

    # compose.yaml names the project, unless .env does.
    project = env.get("COMPOSE_PROJECT_NAME") or PROJECT.findall(compose)[0]
    tag = env.get("TERNAKDATA_IMAGE_TAG") or "latest"
    say(f"id {backup.id}")
    say(f"time {backups.show(backup.time)}")
    say(f"version {backup.version}")
    say(f"project {project}")
    # A published version is the tag of its images. Of images built locally only the tag they
    # had is known.
    if backup.version.startswith("sha-"):
        say(f"tag {backup.version}")
    else:
        say(f"tag {tag}")
        for line in how_to_build(backup.version, tag):
            say(f"build {line}")
    for address in addresses(compose, env):
        say(f"address {address}")


def how_to_build(version: str, tag: str) -> list[str]:
    """What a person must do to have the images of a version that was built locally."""
    commit = version.removeprefix("local").removeprefix("-")
    clean = commit.removesuffix("-dirty")
    named = f"TERNAKDATA_COMMIT={commit} " if commit else ""
    if tag != "latest":
        named += f"TERNAKDATA_IMAGE_TAG={tag} "
    build = f"{named}docker compose --env-file .env.example build"
    if not commit:
        return [
            "The backup was made with images that were built locally, without saying from which",
            "commit. Build them on this server from the same code, in its folder:",
            f"  {build}",
        ]
    lines = [
        f"The backup was made with images that were built locally, from commit {clean}.",
        "Build them on this server too, in a clone of the repository:",
        f"  git checkout {clean}",
        f"  {build}",
    ]
    if commit != clean:
        lines.append(
            "The code also had changes that were not committed, and the backup does not hold "
            "them. Apply them before you build."
        )
    return lines


def addresses(compose: str, env: dict[str, str]) -> list[str]:
    """Where the services listen on the server: `<port> <address> <the port's name in .env>
    <the address's name in .env>`, with `-` for no name."""

    def value(text: str) -> tuple[str, str]:
        named = NAMED.fullmatch(text)
        if named is None:
            return text, "-"
        return env.get(named["name"]) or named["default"] or "", named["name"]

    found = []
    for published in PUBLISHED.finditer(compose):
        port, port_name = value(published["port"])
        address, address_name = value(published["address"] or "0.0.0.0")
        found.append(f"{port} {address} {port_name} {address_name}")
    return found


def install(
    destination: Destination, id: str, changes: dict[str, str], settings: DestinationSettings
) -> None:
    """Writes the compose files and .env, with `changes` in it. Backups go on to the place that
    this one came from."""
    restic, found = existing(destination)
    with _settings(restic, _find(found, id)) as folder:
        shutil.copytree(folder / "install", RESTORED)
    env = RESTORED / ".env"
    text = env.read_text(encoding="utf-8")
    env.unlink()
    changes = changes | {
        "BACKUP_FOLDER": settings.folder,
        "BACKUP_S3_ENDPOINT": settings.s3.endpoint,
        "BACKUP_S3_BUCKET": settings.s3.bucket,
        "BACKUP_S3_FOLDER": settings.s3.folder,
        "BACKUP_S3_ACCESS_KEY": settings.s3.access_key,
        "BACKUP_S3_SECRET_KEY": settings.s3.secret_key,
        "BACKUP_RECOVERY_PASSWORD": os.environ["RESTIC_PASSWORD"],
    }
    # Of these, no line is added for what neither the old server nor this one has.
    had = env_file.read(text)
    changes = {name: value for name, value in changes.items() if value or name in had}
    (RESTORED / UNFINISHED_ENV).write_text(env_file.change(text, changes), encoding="utf-8")
    # .env holds secrets: only its owner may read what is written here, as the installer has it.
    for path in [RESTORED, *RESTORED.rglob("*")]:
        path.chmod(0o700 if path.is_dir() else 0o600)


def data(destination: Destination, id: str) -> None:
    """Puts back the files and PostgreSQL. Only into empty volumes: what is there may be of a
    platform that is in use, or left by a restore that stopped halfway."""
    for volume, what in ((RUSTFS, "RustFS"), (POSTGRES, "PostgreSQL")):
        if any(volume.iterdir()):
            raise BackupError(f"The volume of {what} holds data already. Nothing was changed.")
    restic, found = existing(destination)
    parts = _find(found, id).parts
    # In the order they were copied: a later copy has what changed since, and the earlier ones
    # what was deleted meanwhile, which PostgreSQL's copy may still need.
    for number, part in enumerate(FILES, start=1):
        say(f"Restoring the files ({number} of {len(FILES)})")
        restic.restore(parts[part], Path("/"))
    # Last: without it the platform cannot start as if nothing were missing. It belongs to root
    # until its image, at each start, gives it to its own user.
    say("Restoring PostgreSQL")
    restic.restore(parts[backups.POSTGRES], Path("/"))


def _find(found: list[Backup], id: str) -> Backup:
    backup = next((backup for backup in found if backup.id == id), None)
    if backup is None:
        raise BackupError(f"The backup {id} is gone. See {DOCS}")
    return backup


@contextmanager
def _settings(restic: Restic, backup: Backup) -> Generator[Path]:
    """A folder with the backup's `manifest.json`, and .env and the compose files in `install`."""
    with tempfile.TemporaryDirectory() as folder:
        restic.restore(backup.parts[backups.SETTINGS], Path(folder))
        yield Path(folder)
