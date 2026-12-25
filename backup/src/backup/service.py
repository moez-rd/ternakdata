"""What the service does by itself: a backup at each time of the schedule, or later when the
service or the platform was not there. After it, a check, the removal of old ones and reading a
part of them again."""

import json
import signal
import time
import traceback
from datetime import datetime, timedelta
from typing import NoReturn

from backup import backups, checks, clock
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
    whole_number,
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
        # In how many backups of the schedule everything is read again. 0: never.
        self._parts = whole_number("BACKUP_CHECK_PARTS", settings.check_parts, least=0, most=256)

    def back_up(
        self, destination: Destination, settings: DestinationSettings, *, scheduled: bool = False
    ) -> str:
        """Makes a backup, checks the destination and removes old ones. A `scheduled` one reads a
        part of the backups again too. Gives the damage that is known to be there, or ""."""
        with backups.alone():
            made = backups.make(destination, PlatformSettings.from_environment())
            self.plan.move_on()
            # The backup counts, whatever comes after it.
            try:
                self._look_after(destination, settings, made, scheduled)
            except KeyboardInterrupt:
                say("Stopped. The backup is made. The next one checks and removes what is old.")
                raise SystemExit(130) from None
            found = settings.without_key(checks.damage(destination))
            return f"The backup is made, but old ones are kept: {found}" if found else ""

    def _look_after(
        self, destination: Destination, settings: DestinationSettings, made: str, scheduled: bool
    ) -> None:
        def failed(what: str, error: Exception) -> None:
            _trace_unexpected(error)
            say(f"The backup is made, but {what} {settings.without_key(str(error))}")

        say("Checking the backups")
        try:
            checks.check(destination)
        except checks.Damaged:
            return
        except Exception as error:
            failed("it could not be checked, so no old one is removed.", error)
            return
        # What is left of a damaged destination may be all that there is.
        if not checks.damage(destination):
            try:
                remove_old(destination, self._retention, made)
            except Exception as error:
                failed("old ones could not be removed. The next backup tries it again.", error)
        if scheduled and self._parts:
            try:
                checks.read_part(destination, self._parts)
            except checks.Damaged:
                pass
            except Exception as error:
                failed("that part could not be read. The next backup reads it.", error)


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
                damage = routine.back_up(destination, settings, scheduled=True)
            except backups.AnotherRuns:
                # One made by hand counts as this one, if it succeeds. A check is waited for.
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
                if damage:
                    say(damage)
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
