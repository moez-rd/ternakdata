"""What time it is. The tests set their own."""

from datetime import UTC, datetime


def now() -> datetime:
    return datetime.now(UTC)
