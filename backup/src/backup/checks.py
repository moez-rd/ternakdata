"""Reads backups again, so that damage at the destination is found before a restore needs them.

restic's check looks at the structure: that each file a backup needs is there, in its size. Only
reading a file shows that its content is damaged too. restic reads from the destination, not from
its cache, and divides what it keeps in parts, by the names of the files: so all the parts of one
division, one after the other, read everything.

Damage that was found is noted in the service's volume until a check that reads everything finds
none: another part, or the structure, may well be fine."""

import json
import shutil
from pathlib import Path

from backup.destination import Destination
from backup.output import say
from backup.settings import DOCS, WORK, BackupError

ALL = "all"

# The damage that was found, and in which destination.
DAMAGE = WORK / "damage"
# The number of the part that was read last.
PART = WORK / "part"


class Damaged(BackupError):
    """Something in the backups is missing or changed."""


def check(destination: Destination, read: str = "") -> None:
    """`read`: nothing but the structure, a part such as "3/7", or ALL. Raises `Damaged` when it
    finds damage, and another error when it cannot check. Changes nothing at the destination.

    Call it `alone`, with a destination that has backups."""
    # What a killed check left.
    for left in (WORK / "cache").glob("restic-check-cache-*"):
        shutil.rmtree(left, ignore_errors=True)
    try:
        destination.check_removable()
        lock = True
    # restic could not remove its lock, which would then be in the way of each backup.
    except BackupError:
        lock = False
    found = destination.existing().check(read, lock=lock)
    if found:
        message = (
            f"The check found damage in the backups in {destination.name}: {found}. See "
            f"{DOCS}#damage"
        )
        _write(DAMAGE, json.dumps({"destination": destination.name, "message": message}))
        raise Damaged(message)
    if read == ALL:
        DAMAGE.unlink(missing_ok=True)


def read_part(destination: Destination, parts: int) -> None:
    """Checks, and reads the part that comes after the last one read, of `parts`. One that could
    not be read is the next one again."""
    try:
        last = int(PART.read_text(encoding="utf-8"))
    except FileNotFoundError, ValueError:
        last = 0
    part = last % parts + 1
    say(f"Reading part {part} of {parts} of the backups again")
    try:
        check(destination, f"{part}/{parts}")
    except Damaged:
        _write(PART, str(part))
        raise
    _write(PART, str(part))


def damage(destination: Destination) -> str:
    """What a check found before and none has cleared, or "" for nothing."""
    try:
        noted = json.loads(DAMAGE.read_text(encoding="utf-8"))
    except FileNotFoundError, ValueError:
        return ""
    return noted["message"] if noted["destination"] == destination.name else ""


def _write(file: Path, text: str) -> None:
    new = file.with_suffix(".new")
    new.write_text(text, encoding="utf-8")
    new.replace(file)
