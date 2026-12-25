"""When backups are made: a cron pattern, read in a time zone.

Takes the patterns that jobs take, and reads them as the orchestrator does
(control-plane/src/control_plane/jobs/cron.py, orchestrator/src/scheduler.rs): the common
five-field form, or an alias such as @daily."""

import re
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, available_timezones

from backup.settings import BackupError

ALIASES = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@hourly": "0 * * * *",
}
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
DAYS = ("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT")
# Name, lowest and highest value, and the names it takes.
FIELDS: tuple[tuple[str, int, int, dict[str, int]], ...] = (
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day of month", 1, 31, {}),
    ("month", 1, 12, {name: number for number, name in enumerate(MONTHS, start=1)}),
    # 0 and 7 are both Sunday.
    ("day of week", 0, 7, {name: number for number, name in enumerate(DAYS)}),
)
# *, 5, 1-5 or MON-FRI, each with an optional /step. A step needs * or a range.
ITEM = re.compile(r"(?:(\*)|([A-Z0-9]+)(?:-([A-Z0-9]+))?)(?:/([0-9]+))?")
# The longest wait for a pattern that ever comes: 29 February, over a century without a leap day.
FARTHEST = timedelta(days=8 * 366)


class Schedule:
    def __init__(self, cron: str, timezone: str) -> None:
        """Refuses what cannot be right, naming the setting in .env."""
        if timezone not in available_timezones():
            raise BackupError(
                f"BACKUP_TIMEZONE in .env is not a time zone: {timezone}. Use a name such as UTC "
                "or Asia/Jakarta."
            )
        self.cron = " ".join(cron.split())
        self.timezone = ZoneInfo(timezone)
        try:
            self._read()
            self.next(datetime.now(UTC))
        except ValueError as error:
            raise BackupError(
                f"BACKUP_SCHEDULE in .env is wrong: {error}. Write it as 0 2 * * *, which is "
                "every day at 02:00."
            ) from error

    def __str__(self) -> str:
        return f"{self.cron} ({self.timezone.key})"

    def next(self, after: datetime) -> datetime:
        """The first time after `after`, in UTC."""
        day = after.astimezone(self.timezone).date()
        end = day + FARTHEST
        while day <= end:
            times = [at for at in self._times(day) if at > after]
            if times:
                return min(times)
            day += timedelta(days=1)
        raise ValueError(f"{self.cron} never comes")

    def time_between(self, moment: datetime) -> timedelta:
        """From the last time before a moment, or at it, to the first one after."""
        day = moment.astimezone(self.timezone).date()
        while not (times := [at for at in self._times(day) if at <= moment]):
            day -= timedelta(days=1)
        return self.next(moment) - max(times)

    def show(self, moment: datetime) -> str:
        return f"{moment.astimezone(self.timezone):%Y-%m-%d %H:%M} ({self.timezone.key})"

    def _times(self, day: date) -> list[datetime]:
        matches = (day.day in self._days_of_month, day.isoweekday() % 7 in self._weekdays)
        # As cron has it: either, when both are set.
        both_set = not (self._any_day_of_month or self._any_weekday)
        if day.month not in self._months or not (any(matches) if both_set else all(matches)):
            return []
        # When clocks go back, the first of the two. When they go forward, a time that is
        # skipped comes as much later as they went forward.
        return [
            datetime.combine(day, time(hour, minute), self.timezone).astimezone(UTC)
            for hour in self._hours
            for minute in self._minutes
        ]

    def _read(self) -> None:
        parts = ALIASES.get(self.cron.lower(), self.cron).upper().split(" ")
        if len(parts) != len(FIELDS):
            raise ValueError(
                "it needs five fields: minute, hour, day of month, month and day of week"
            )
        self._minutes, self._hours, self._days_of_month, self._months, weekdays = (
            _values(part, field) for part, field in zip(parts, FIELDS, strict=True)
        )
        self._weekdays = {day % 7 for day in weekdays}
        self._any_day_of_month, self._any_weekday = parts[2] == "*", parts[4] == "*"


def _values(part: str, field: tuple[str, int, int, dict[str, int]]) -> set[int]:
    name, low, high, _ = field
    values: set[int] = set()
    for item in part.split(","):
        match = ITEM.fullmatch(item)
        if match is None:
            raise ValueError(f"{part} is not a valid {name}")
        star, start, end, step = match.groups()
        if step is not None and int(step) == 0:
            raise ValueError(f"a step must be at least 1, not {part}")
        if step is not None and not star and end is None:
            raise ValueError(f"a step needs * or a range before it, as in */{step}, not {part}")
        first = low if star else _value(start, field)
        last = high if star else _value(end, field) if end is not None else first
        if first > last:
            raise ValueError(f"a range must go up, as in 1-5, not {part}")
        values.update(range(first, last + 1, int(step or 1)))
    return values


def _value(text: str, field: tuple[str, int, int, dict[str, int]]) -> int:
    name, low, high, names = field
    if text in names:
        return names[text]
    if not text.isdigit():
        raise ValueError(f"{text} is not a valid {name}")
    if not low <= int(text) <= high:
        raise ValueError(f"the {name} must be from {low} to {high}, not {text}")
    return int(text)
