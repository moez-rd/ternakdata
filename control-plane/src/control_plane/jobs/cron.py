"""Checks schedules (cron patterns) and time zones as users write them.

The orchestrator computes when a schedule fires, with its own cron library: this only
makes sure a pattern is one it reads the same way. That is the common five-field form,
or an alias such as @daily, without the extensions some cron libraries add (L, W, #).
"""

import re
import zoneinfo
from functools import cache

ALIASES = {"@yearly", "@annually", "@monthly", "@weekly", "@daily", "@hourly"}
MONTHS = {
    name: number
    for number, name in enumerate(
        ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"),
        start=1,
    )
}
DAYS = {
    name: number for number, name in enumerate(("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"))
}
# Name, lowest and highest value, and the names it takes.
FIELDS: tuple[tuple[str, int, int, dict[str, int]], ...] = (
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day of month", 1, 31, {}),
    ("month", 1, 12, MONTHS),
    # 0 and 7 are both Sunday.
    ("day of week", 0, 7, DAYS),
)
# *, 5, 1-5 or MON-FRI, each with an optional /step. A step needs * or a range.
ITEM = re.compile(r"^(?:(\*)|([A-Z0-9]+)(?:-([A-Z0-9]+))?)(?:/(\d+))?$")


def check_cron(value: str) -> str:
    """The pattern, tidied: single spaces, names in capitals. Raises ValueError, saying
    what is wrong."""
    pattern = " ".join(value.split())
    if pattern.lower() in ALIASES:
        return pattern.lower()
    parts = pattern.upper().split(" ")
    if len(parts) != 5:
        raise ValueError(
            "A schedule has five fields: minute, hour, day of month, month and day of week"
        )
    for part, field in zip(parts, FIELDS, strict=True):
        for item in part.split(","):
            _check_item(item, part, field)
    return " ".join(parts)


def _check_item(item: str, part: str, field: tuple[str, int, int, dict[str, int]]) -> None:
    name = field[0]
    match = ITEM.match(item)
    if match is None:
        raise ValueError(f"Not a valid {name}: {part}")
    star, start, end, step = match.groups()
    if step is not None and int(step) == 0:
        raise ValueError(f"A step must be at least 1: {part}")
    if star:
        return
    if step is not None and end is None:
        raise ValueError(f"A step needs * or a range before it, as in */{step}: {part}")
    first = _value(start, field)
    last = _value(end, field) if end is not None else first
    if first > last:
        raise ValueError(f"A range must go up, as in 1-5: {part}")


def _value(text: str, field: tuple[str, int, int, dict[str, int]]) -> int:
    name, low, high, names = field
    if text.isdigit():
        value = int(text)
    elif text in names:
        value = names[text]
    else:
        raise ValueError(f"Not a valid {name}: {text}")
    if not low <= value <= high:
        raise ValueError(f"The {name} must be from {low} to {high}: {text}")
    return value


def check_timezone(value: str) -> str:
    if value not in _timezones():
        raise ValueError(f"Not a time zone: {value}. Use a name such as UTC or Asia/Jakarta")
    return value


@cache
def _timezones() -> frozenset[str]:
    return frozenset(zoneinfo.available_timezones())
