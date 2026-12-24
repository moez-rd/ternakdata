"""The commands of the service: `docker compose run --rm backup <command>`."""

import argparse
import re
import signal
import sys

from backup import backups
from backup.destination import Destination, Folder
from backup.output import say, size
from backup.restic import DestinationLost
from backup.s3 import S3
from backup.settings import DOCS, BackupError, Settings

OFF = f"Backups are off: neither BACKUP_FOLDER nor BACKUP_S3_ENDPOINT is set in .env. See {DOCS}"
# restic notes what it stored every ten minutes, and at the end of each part.
KEPT = "The next backup uses what this one stored, but for the last ten minutes at most."


def main() -> int:
    parser = argparse.ArgumentParser(prog="backup", description="Backs up the whole platform.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("now", help="make a backup and show how it goes")
    commands.add_parser("list", help="list the complete backups, the newest first")
    commands.add_parser("serve", help="stay up, as the service does")
    command = parser.parse_args().command

    settings = Settings.from_environment()
    if command == "serve":
        serve(settings)
        return 0
    # A stopped container: ends as Ctrl+C does.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        destination = choose(settings)
        if destination is None:
            raise BackupError(OFF)
        if command == "now":
            backups.make(destination, settings)
        else:
            show_list(destination)
    # An OSError is a full disk, most likely.
    except (BackupError, OSError) as error:
        print(f"Error: {without_key(str(error), settings)}", file=sys.stderr)
        if command == "now" and isinstance(error, DestinationLost):
            print(KEPT, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(f"Stopped. {KEPT}", file=sys.stderr)
        return 130
    return 0


def choose(settings: Settings) -> Destination | None:
    """The backup destination, or None when backups are off. Refuses settings that cannot be
    right, and does not try it yet."""
    s3 = any(vars(settings.s3).values())
    if settings.folder and s3:
        raise BackupError(
            "BACKUP_FOLDER and BACKUP_S3_ settings are both in .env. Backups go to one place: "
            "remove the others."
        )
    if s3:
        return S3(settings.s3)
    return Folder(settings.folder) if settings.folder else None


def without_key(message: str, settings: Settings) -> str:
    """What the storage says may hold the key it was given."""
    for key in filter(None, [settings.s3.access_key, settings.s3.secret_key]):
        message = re.sub(rf"(?<![\w-]){re.escape(key)}(?![\w-])", "***", message)
    return message


def serve(settings: Settings) -> None:
    try:
        destination = choose(settings)
    except BackupError as error:
        say(f"Backups cannot be made: {error}")
    else:
        say(
            f"Backups go to {destination.name}. Make one with: docker compose run --rm backup now"
            if destination
            else OFF
        )
    signal.pause()


def show_list(destination: Destination) -> None:
    restic = destination.repository()
    found = backups.complete(restic.snapshots()) if restic else []
    if not found:
        say(f"No backups in {destination.name} yet")
        return
    rows = [("TIME", "VERSION", "SIZE")]
    rows += [(backups.show(backup.time), backup.version, size(backup.bytes)) for backup in found]
    widths = [max(len(row[column]) for row in rows) for column in range(2)]
    for time, version, amount in rows:
        say(f"{time:{widths[0]}}  {version:{widths[1]}}  {amount}")
