"""The commands of the service: `docker compose run --rm backup <command>`. scripts/restore.sh
and restore.ps1 run those of `restore`."""

import argparse
import signal
import sys
from typing import NoReturn

from backup import backups, checks, restore, service
from backup.backups import Backup
from backup.destination import Destination, Folder, WrongPassword
from backup.output import say, size
from backup.restic import DestinationLost
from backup.s3 import S3
from backup.service import Plan, Routine
from backup.settings import DOCS, BackupError, DestinationSettings, RoutineSettings

OFF = f"Backups are off: neither BACKUP_FOLDER nor BACKUP_S3_ENDPOINT is set in .env. See {DOCS}"
# restic notes what it stored every ten minutes, and at the end of each part.
KEPT = "The next backup uses what this one stored, but for the last ten minutes at most."
# The exit code for a wrong recovery password, so that a restore can ask for it again.
WRONG_PASSWORD = 3


def main() -> int:
    arguments = _parser().parse_args()
    settings = DestinationSettings.from_environment()
    # A stopped container: ends as Ctrl+C does.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        if arguments.command == "serve":
            serve(settings)
        destination = choose(settings)
        if destination is None:
            raise BackupError(OFF)
        if arguments.command == "now":
            routine = Routine(RoutineSettings.from_environment())
            if damage := routine.back_up(destination, settings):
                raise checks.Damaged(damage)
        elif arguments.command == "check":
            check(destination, read_all=arguments.read_all)
        elif arguments.command == "list":
            repository = destination.repository()
            found = backups.complete(repository.snapshots()) if repository else []
            if found:
                show_list(found)
            else:
                say(f"No backups in {destination.name} yet")
        elif arguments.step == "list":
            show_list(restore.existing(destination)[1])
        elif arguments.step == "look":
            restore.look(destination, arguments.backup)
        elif arguments.step == "install":
            restore.install(destination, arguments.backup, dict(arguments.changes), settings)
        else:
            restore.data(destination, arguments.backup)
    # An OSError is a full disk, most likely.
    except (BackupError, OSError) as error:
        print(f"Error: {settings.without_key(str(error))}", file=sys.stderr)
        if arguments.command == "now" and isinstance(error, DestinationLost):
            print(KEPT, file=sys.stderr)
        return WRONG_PASSWORD if isinstance(error, WrongPassword) else 1
    except KeyboardInterrupt:
        print(f"Stopped. {KEPT}" if arguments.command == "now" else "Stopped.", file=sys.stderr)
        return 130
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="backup", description="Backs up the whole platform.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("now", help="make a backup, show how it goes and remove old ones")
    commands.add_parser("list", help="list the complete backups, the newest first")
    commands.add_parser(
        "check", help="check that the backups are all there, and can be read"
    ).add_argument("--read-all", action="store_true", help="read all their data again")
    commands.add_parser("serve", help="stay up and back up by the schedule, as the service does")
    steps = commands.add_parser(
        "restore", help="the steps of a restore, for scripts/restore.sh and restore.ps1"
    ).add_subparsers(dest="step", required=True)
    steps.add_parser("list", help="list the complete backups, of which there must be one")
    look = steps.add_parser("look", help="say what a restore needs to know of a backup")
    look.add_argument("backup", help=f"its time as the list shows it, or {restore.NEWEST}")
    install = steps.add_parser("install", help="write its .env and compose files")
    install.add_argument("backup", metavar="id")
    install.add_argument(
        "changes", metavar="NAME=value", nargs="*", type=_setting, help="what .env has instead"
    )
    data = steps.add_parser("data", help="put back the files and PostgreSQL")
    data.add_argument("backup", metavar="id")
    return parser


def _setting(text: str) -> tuple[str, str]:
    name, separator, value = text.partition("=")
    if not separator:
        raise argparse.ArgumentTypeError(f"{text} is not NAME=value")
    return name, value


def choose(settings: DestinationSettings) -> Destination | None:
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


def serve(settings: DestinationSettings) -> NoReturn:
    try:
        destination = choose(settings)
        if destination is None:
            say(OFF)
            # Else those of the time without one would count as missed when it is set again.
            Plan.forget()
        else:
            routine = Routine(RoutineSettings.from_environment())
            say(
                f"Backups go to {destination.name}, by the schedule {routine.schedule}. Make one "
                "now with: docker compose run --rm backup now"
            )
            service.run(destination, settings, routine)
    except BackupError as error:
        say(f"Backups cannot be made: {error}")
    service.stay_up()


def check(destination: Destination, *, read_all: bool) -> None:
    with backups.alone():
        if destination.repository() is None:
            say(f"No backups in {destination.name} yet")
            return
        read = "and reading all their data" if read_all else "without reading their data"
        say(f"Checking the backups in {destination.name}, {read}")
        checks.check(destination, checks.ALL if read_all else "")
        if found := checks.damage(destination):
            raise checks.Damaged(
                f"{found}\nThis check did not see it again. Run it with --read-all."
            )
        say("No damage found")


def show_list(found: list[Backup]) -> None:
    """A table, in which two spaces or more divide the columns."""
    rows = [("TIME", "VERSION", "INSTALLATION", "SIZE")]
    rows += [
        (backups.show(backup.time), backup.version, backup.installation, size(backup.bytes))
        for backup in found
    ]
    widths = [max(len(row[column]) for row in rows) for column in range(3)]
    for *cells, amount in rows:
        padded = [f"{cell:{width}}" for cell, width in zip(cells, widths, strict=True)]
        say("  ".join([*padded, amount]))
