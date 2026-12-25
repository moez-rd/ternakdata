"""What the service does by itself: a backup at each time of the schedule, or later when the
service or the platform was not there, and old ones removed after it."""

import json
import signal
import time
import traceback
from datetime import datetime, timedelta
from typing import NoReturn

from backup import backups, clock
from backup.destination import Destination
from backup.output import say
from backup.retention import Retention, remove_old
from backup.schedule import Schedule
from backup.settings import (
    WORK,
    BackupError,
    DestinationSettings,
    PlatformSettings,
    RoutineSettings,
)

# How often it looks whether a backup is due, in seconds.
EVERY = 5
# After a start of the server, PostgreSQL and the network may take a moment.
AFTER_START = timedelta(minutes=1)
AFTER_FAILURE = timedelta(hours=1)


class Plan:
    """When the next backup is due. Kept in the service's volume, so that a time that passes
    while nothing runs is not lost, and so that one made by hand counts too."""

    FILE = WORK / "next"

    def __init__(self, schedule: Schedule) -> None:
        self._schedule = schedule

    def next(self) -> datetime:
        """In the past when a backup is due. Counted from now when there is no plan yet, or the
        schedule has changed."""
        try:
            plan = json.loads(self.FILE.read_text(encoding="utf-8"))
            if plan["schedule"] == str(self._schedule):
                return datetime.fromisoformat(plan["next"])
        # What a power failure left of the file, too.
        except FileNotFoundError, ValueError:
            pass
        return self.move_on()

    def move_on(self) -> datetime:
        """To the first time after now. Several times that were missed count as one."""
        time = self._schedule.next(clock.now())
        plan = {"schedule": str(self._schedule), "next": time.isoformat()}
        new = self.FILE.with_suffix(".new")
        new.write_text(json.dumps(plan), encoding="utf-8")
        new.replace(self.FILE)
        return time

    @classmethod
    def forget(cls) -> None:
        cls.FILE.unlink(missing_ok=True)


class Routine:
    def __init__(self, settings: RoutineSettings) -> None:
        """Refuses settings that cannot be right."""
        self.schedule = Schedule(settings.schedule, settings.timezone)
        self.plan = Plan(self.schedule)
        self._retention = Retention.read(
            settings.keep_daily, settings.keep_weekly, self.schedule.timezone
        )

    def back_up(self, destination: Destination, settings: DestinationSettings) -> None:
        """Makes a backup, then removes old ones."""
        with backups.alone():
            made = backups.make(destination, PlatformSettings.from_environment())
            self.plan.move_on()
            # The backup counts, whatever comes after it.
            try:
                remove_old(destination, self._retention, made)
            except Exception as error:
                _trace_unexpected(error)
                say(
                    "The backup is made, but old ones could not be removed. The next backup tries "
                    f"it again. {settings.without_key(str(error))}"
                )
            except KeyboardInterrupt:
                say("Stopped. The backup is made. The next one removes what is old.")
                raise SystemExit(130) from None


def run(destination: Destination, settings: DestinationSettings, routine: Routine) -> NoReturn:
    """Makes the backups that are due, forever. One that fails is tried again later."""
    not_before = clock.now()
    due = routine.plan.next()
    if due <= not_before:
        say(f"The backup of {routine.schedule.show(due)} was missed. It is made in a minute.")
        not_before += AFTER_START
    else:
        say(f"The next backup is made at {routine.schedule.show(due)}")

    while True:
        # Read each time: a backup made by hand moves it on.
        if routine.plan.next() <= clock.now() >= not_before:
            try:
                routine.back_up(destination, settings)
            except backups.AnotherRuns:
                # One made by hand. It counts as this one, if it succeeds.
                pass
            # Whatever it is, the next one may succeed.
            except Exception as error:
                _trace_unexpected(error)
                not_before = clock.now() + AFTER_FAILURE
                say(
                    f"The backup failed: {settings.without_key(str(error))}\n"
                    f"It is tried again at {routine.schedule.show(not_before)}"
                )
            else:
                say(f"The next backup is made at {routine.schedule.show(routine.plan.next())}")
        time.sleep(EVERY)


def _trace_unexpected(error: Exception) -> None:
    """For one whose message does not say enough."""
    if not isinstance(error, BackupError | OSError):
        traceback.print_exception(error)


def stay_up() -> NoReturn:
    """For a service that has nothing to do: compose starts one that ends again and again."""
    while True:
        signal.pause()
