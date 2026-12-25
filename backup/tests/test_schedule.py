"""When the schedule in .env comes: as jobs' schedules do (orchestrator/src/scheduler.rs)."""

from datetime import datetime, timedelta

import pytest

from backup.schedule import Schedule
from backup.settings import BackupError


def next_after(cron: str, timezone: str, after: str) -> str:
    return f"{Schedule(cron, timezone).next(datetime.fromisoformat(after)):%Y-%m-%dT%H:%MZ}"


@pytest.mark.parametrize(
    ("cron", "expected"),
    [
        # 2026-12-07 is a Monday.
        ("0 2 * * *", "2026-12-08T02:00Z"),
        ("@daily", "2026-12-08T00:00Z"),
        ("@hourly", "2026-12-07T11:00Z"),
        ("@weekly", "2026-12-13T00:00Z"),
        ("@monthly", "2027-01-01T00:00Z"),
        ("@annually", "2027-01-01T00:00Z"),
        ("5 10 * * *", "2026-12-08T10:05Z"),
        ("30 2 1,15 JAN-JUN MON-FRI", "2027-01-01T02:30Z"),
        ("0 0 * * 7", "2026-12-13T00:00Z"),
        ("0 0 * * sun", "2026-12-13T00:00Z"),
        ("0-30/10 12 * * *", "2026-12-07T12:00Z"),
        ("*/20  10 * * *", "2026-12-07T10:20Z"),
        # Either, when both days are set: the 13th, or the Friday before it.
        ("0 0 13 * FRI", "2026-12-11T00:00Z"),
        ("0 0 29 2 *", "2028-02-29T00:00Z"),
    ],
)
def test_patterns_as_jobs_take_them(cron: str, expected: str) -> None:
    assert next_after(cron, "UTC", "2026-12-07T10:05:00Z") == expected


@pytest.mark.parametrize(
    ("after", "expected"),
    [
        ("2026-12-07T10:00:00Z", "2026-12-08T01:30Z"),
        # The clocks go forward from 02:00 to 03:00, so 02:30 is 03:30.
        ("2026-03-29T00:00:00Z", "2026-03-29T01:30Z"),
        # They go back from 03:00 to 02:00, so 02:30 comes twice: once is enough.
        ("2026-10-24T12:00:00Z", "2026-10-25T00:30Z"),
        ("2026-10-25T00:30:00Z", "2026-10-26T01:30Z"),
    ],
)
def test_the_time_zone_has_its_own_clock(after: str, expected: str) -> None:
    assert next_after("30 2 * * *", "Europe/Berlin", after) == expected


@pytest.mark.parametrize(
    ("cron", "said"),
    [
        ("", "it needs five fields"),
        ("daily", "it needs five fields"),
        ("0 0 2 * * *", "it needs five fields"),
        ("02:00 * * * *", "02:00 is not a valid minute"),
        ("0 24 * * *", "the hour must be from 0 to 23, not 24"),
        ("0 2 * * MONDAY", "MONDAY is not a valid day of week"),
        ("0 2 * * 5-1", "a range must go up, as in 1-5, not 5-1"),
        ("0 5/2 * * *", "a step needs * or a range before it, as in */2, not 5/2"),
        ("*/0 2 * * *", "a step must be at least 1, not */0"),
        ("0 2 L * *", "L is not a valid day of month"),
        ("0 2 30 2 *", "0 2 30 2 * never comes"),
    ],
)
def test_a_wrong_pattern_says_why(cron: str, said: str) -> None:
    with pytest.raises(BackupError) as error:
        Schedule(cron, "UTC")
    assert str(error.value).startswith(f"BACKUP_SCHEDULE in .env is wrong: {said}")


@pytest.mark.parametrize(
    ("cron", "moment", "days"),
    [
        ("0 2 * * *", "2026-03-02T01:59", 1),
        ("0 2 * * *", "2026-03-02T02:00", 1),
        ("0 2 * * *", "2026-03-02T14:00", 1),
        # From Friday to Monday.
        ("0 2 * * MON-FRI", "2026-03-06T02:10", 3),
        ("0 2 * * MON-FRI", "2026-03-05T02:10", 1),
        ("0 2 1 * *", "2026-02-10T00:00", 28),
        ("0 2 29 2 *", "2026-01-01T00:00", 4 * 365 + 1),
    ],
)
def test_the_time_between_two(cron: str, moment: str, days: int) -> None:
    between = Schedule(cron, "UTC").time_between(datetime.fromisoformat(f"{moment}+00:00"))
    assert between == timedelta(days=days)
