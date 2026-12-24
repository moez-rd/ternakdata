"""The commands of the service: `docker compose run --rm backup <command>`."""

import argparse
import signal
import sys

from backup import backups
from backup.destination import Folder
from backup.output import say, size
from backup.settings import BackupError, Settings

DOCS = "https://moez-rd.github.io/ternakdata/backup"
OFF = f"Backups are off: BACKUP_FOLDER is not set in .env. See {DOCS}"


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
        if not settings.folder:
            raise BackupError(OFF)
        folder = Folder(settings.folder)
        if command == "now":
            backups.make(folder, settings)
        else:
            show_list(folder)
    # An OSError is a full disk, most likely.
    except (BackupError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        # restic notes what it stored every ten minutes, and at the end of each part.
        print(
            "Stopped. The next backup uses what this one stored, but for the last ten minutes "
            "at most.",
            file=sys.stderr,
        )
        return 130
    return 0


def serve(settings: Settings) -> None:
    if settings.folder:
        say(f"Backups go to {settings.folder}. Make one with: docker compose run --rm backup now")
    else:
        say(OFF)
    signal.pause()


def show_list(folder: Folder) -> None:
    restic = folder.repository()
    found = backups.complete(restic.snapshots()) if restic else []
    if not found:
        say(f"No backups in {folder.name} yet")
        return
    rows = [("TIME", "VERSION", "SIZE")]
    rows += [(backups.show(backup.time), backup.version, size(backup.bytes)) for backup in found]
    widths = [max(len(row[column]) for row in rows) for column in range(2)]
    for time, version, amount in rows:
        say(f"{time:{widths[0]}}  {version:{widths[1]}}  {amount}")
