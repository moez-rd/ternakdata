"""Removes old backups: which ones, and what else this installation left at the destination.

Always whole backups, and only those of this installation. Another one may use the same
destination, such as the server that this one was restored from."""

from collections.abc import Callable, Hashable
from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo

from backup import backups
from backup.backups import Backup
from backup.destination import Destination
from backup.output import say, size
from backup.settings import whole_number


@dataclass(frozen=True)
class Retention:
    daily: int
    weekly: int
    # In which days and weeks are counted.
    timezone: ZoneInfo

    @classmethod
    def read(cls, daily: str, weekly: str, timezone: ZoneInfo) -> Retention:
        return cls(
            whole_number("BACKUP_KEEP_DAILY", daily, least=1),
            whole_number("BACKUP_KEEP_WEEKLY", weekly, least=0),
            timezone,
        )

    def old(self, found: list[Backup]) -> list[Backup]:
        """Those to remove. Keeps the newest backup of each of the last days that have one, and
        of each of the last weeks, which start on Monday. So days without a backup make none go
        sooner."""

        def newest(of: Callable[[date], Hashable], count: int) -> list[str]:
            kept: dict[Hashable, str] = {}
            for backup in sorted(found, key=lambda backup: backup.time, reverse=True):
                kept.setdefault(of(backup.time.astimezone(self.timezone).date()), backup.id)
            return list(kept.values())[:count]

        kept = {
            *newest(lambda day: day, self.daily),
            *newest(lambda day: day.isocalendar()[:2], self.weekly),
        }
        return [backup for backup in found if backup.id not in kept]


def remove_old(destination: Destination, retention: Retention, made: str) -> list[Backup]:
    """Call it after a backup succeeded, `made`, and still `alone`. Gives all backups that are left
    at the destination."""
    say("Removing old backups")
    destination.check_removable()
    restic = destination.existing()
    snapshots = restic.snapshots()
    ours = backups.installation()
    found = backups.complete(snapshots)
    old = [
        backup
        for backup in retention.old([backup for backup in found if backup.installation == ours])
        # With a clock that was set back, the new one is not the newest.
        if backup.id != made
    ]
    freed = restic.remove(
        [
            *(snapshot for backup in old for snapshot in backup.parts.values()),
            # The new backup has used what these stored.
            *backups.unfinished(snapshots, ours),
        ]
    )
    for backup in old:
        say(f"  Removed the backup of {backups.show(backup.time)}")
    say(f"{size(freed)} freed")
    return [backup for backup in found if backup not in old]
