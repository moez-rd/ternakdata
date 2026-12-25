"""What the service does: a backup at each time of the schedule, or later when the service or the
platform was not there. After it, a check, the removal of old ones and reading a part of them
again. And what platform admins ask for in the control plane, which the history passes on."""

import json
import time
import traceback
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Any, NoReturn

from backup import backups, checks, clock, history
from backup.destination import Destination, NoBackups
from backup.history import History, Item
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

# How often it looks whether a backup is due or asked for, in seconds.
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
        # As the control plane shows it.
        self.shown = {
            "schedule": self.schedule.cron,
            "timezone": self.schedule.timezone.key,
            "keep_daily": self._retention.daily,
            "keep_weekly": self._retention.weekly,
        }
        # In how many backups of the schedule everything is read again. 0: never.
        self._parts = whole_number("BACKUP_CHECK_PARTS", settings.check_parts, least=0, most=256)

    def back_up(
        self,
        destination: Destination,
        settings: DestinationSettings,
        noted: History,
        cause: str,
        *,
        read_part: bool = False,
    ) -> str:
        """Makes a backup, checks the destination and removes old ones. With `read_part`, reads a
        part of the backups again too. Gives the damage that is known to be there, or ""."""
        with backups.alone(), noted.record(history.BACKUP, cause) as item:
            size = backups.make(
                destination, PlatformSettings.from_environment(), item.id, _steps(item)
            )
            noted.made(item, size)
            self.plan.move_on()
            # The backup counts, whatever comes after it.
            try:
                self._look_after(destination, settings, noted, item, read_part)
            except KeyboardInterrupt:
                item.warnings.append("It was stopped before old backups were checked and removed.")
                say("Stopped. The backup is made. The next one checks and removes what is old.")
                raise SystemExit(130) from None
            damage = checks.damage(destination)
            if damage is None:
                return ""
            item.warnings.append(f"Old backups are kept, as a check found damage: {damage.found}")
            message = settings.without_secrets(damage.message)
            return f"The backup is made, but old ones are kept: {message}"

    def _look_after(
        self,
        destination: Destination,
        settings: DestinationSettings,
        noted: History,
        item: Item,
        read_part: bool,
    ) -> None:
        def failed(what: str, error: Exception) -> None:
            _trace_unexpected(error)
            item.warnings.append(f"{what[0].upper()}{what[1:]} {error}")
            say(f"The backup is made, but {what} {settings.without_secrets(str(error))}")

        step = _steps(item)
        step("Checking the backups")
        try:
            checks.check(destination)
        except checks.Damaged:
            return
        except Exception as error:
            failed("it could not be checked, so no old one is removed.", error)
            return
        # What is left of a damaged destination may be all that there is.
        if not checks.damage(destination):
            step("Removing old backups")
            try:
                noted.match(remove_old(destination, self._retention, item.id))
            except Exception as error:
                failed("old ones could not be removed. The next backup tries it again.", error)
        if read_part and self._parts:
            try:
                checks.read_part(destination, self._parts, step)
            except checks.Damaged:
                pass
            except Exception as error:
                failed("a part could not be read again. The next backup reads it.", error)


def check(destination: Destination, noted: History, cause: str, *, read_all: bool) -> None:
    """Checks the backups. Raises `Damaged` when damage is known to be there, also when it was
    found before and this check cannot say that it is gone."""
    reads = history.ALL if read_all else history.STRUCTURE
    with backups.alone(), noted.record(history.CHECK, cause, reads) as item:
        if destination.repository() is None:
            raise NoBackups(f"No backups in {destination.name} yet")
        how = "and reading all their data" if read_all else "without reading their data"
        say(f"Checking the backups in {destination.name}, {how}")
        item.now("Reading all data of the backups" if read_all else "Checking the backups")
        checks.check(destination, checks.ALL if read_all else "")
        if damage := checks.damage(destination):
            raise checks.Damaged(
                f"{damage.message}\nThis check did not see it again. Only one that reads all data, "
                "with --read-all, can say that it is gone."
            )
        say("No damage found")


class Service:
    """Makes the backups that are due, and what the history asks for. A backup of the schedule that
    fails is tried again later."""

    def __init__(
        self,
        destination: Destination,
        settings: DestinationSettings,
        routine: Routine,
        noted: History,
    ) -> None:
        self._destination = destination
        self._settings = settings
        self._routine = routine
        self._history = noted
        # When a backup of the schedule may be made.
        self._not_before = clock.now()
        # When the history is compared with the destination. None: it was.
        self._compare_at: datetime | None = clock.now()
        self._good_since: datetime | None = None

    def run(self) -> NoReturn:
        schedule, due = self._routine.schedule, self._routine.plan.next()
        if due <= self._not_before:
            say(f"The backup of {schedule.show(due)} was missed. It is made in a minute.")
            self._not_before += AFTER_START
        else:
            say(f"The next backup is made at {schedule.show(due)}")
        with self._history.present():
            while True:
                self._turn()
                time.sleep(EVERY)

    def _turn(self) -> None:
        look = self._history.look(self._state())
        request = None
        if look is not None:
            self._good_since = look.good_since
            request = look.request
        # Read each time: a backup made by hand moves it on.
        is_due = self._routine.plan.next() <= clock.now() >= self._not_before
        try:
            if request is not None:
                self._answer(request, is_due)
            elif is_due:
                self._keep_to_the_schedule()
            elif look is not None:
                self._compare(look.running)
        # One made by hand counts as the one that is due, if it succeeds. A check is waited for.
        # Then the request is still there, but for one that the other took along.
        except backups.AnotherRuns, history.NoRequest:
            pass

    def _answer(self, request: history.Request, is_due: bool) -> None:
        say(f"A {request.kind} was asked for in the control plane")
        try:
            if request.kind == history.CHECK:
                read_all = request.reads == history.ALL
                check(self._destination, self._history, history.PERSON, read_all=read_all)
            else:
                # It counts as the one of the schedule.
                self._back_up(history.PERSON, read_part=is_due)
        except backups.AnotherRuns, history.NoRequest:
            raise
        except Exception as error:
            _trace_unexpected(error)
            say(f"The {request.kind} failed: {self._settings.without_secrets(str(error))}")

    def _keep_to_the_schedule(self) -> None:
        try:
            self._back_up(history.SCHEDULE, read_part=True)
        except backups.AnotherRuns:
            raise
        # Whatever it is, the next one may succeed.
        except Exception as error:
            _trace_unexpected(error)
            self._not_before = clock.now() + AFTER_FAILURE
            say(
                f"The backup failed: {self._settings.without_secrets(str(error))}\n"
                f"It is tried again at {self._routine.schedule.show(self._not_before)}"
            )

    def _back_up(self, cause: str, *, read_part: bool) -> None:
        damage = self._routine.back_up(
            self._destination, self._settings, self._history, cause, read_part=read_part
        )
        if damage:
            say(damage)
        next = self._routine.plan.next()
        say(f"The next backup is made at {self._routine.schedule.show(next)}")

    def _compare(self, running: Sequence[str]) -> None:
        """Brings the history in line with the destination: once after the start, which may be the
        first one after a restore, and when it has items of a program that was killed."""
        now = clock.now()
        is_time = self._compare_at is not None and self._compare_at <= now
        # Without waiting for the lock, nor keeping it from a command.
        if not (running or is_time) or backups.one_runs():
            return
        try:
            repository = self._destination.repository()
            found = backups.complete(repository.snapshots()) if repository else []
        except Exception as error:
            _trace_unexpected(error)
            self._compare_at = now + AFTER_FAILURE
            say(
                "The backup history could not be compared with the destination: "
                f"{self._settings.without_secrets(str(error))}"
            )
        else:
            # Its backup may be there by now, and not in what was found.
            if backups.one_runs():
                return
            if self._history.match(found, running):
                self._compare_at = None
        self._history.settle(running)

    def _state(self) -> dict[str, Any]:
        """For the control plane."""
        now, schedule = clock.now(), self._routine.schedule
        next = self._routine.plan.next()
        if next <= now:
            next = self._not_before if self._not_before > now else schedule.next(now)
        late = None
        if self._good_since is not None:
            late = self._good_since + 2 * schedule.time_between(self._good_since)
        return {
            "is_off": False,
            **shown(self._destination, self._settings),
            **self._routine.shown,
            "next_at": next.isoformat(),
            "late_at": late and late.isoformat(),
        }


def shown(destination: Destination, settings: DestinationSettings) -> dict[str, Any]:
    """What the control plane shows of a destination."""
    damage = checks.damage(destination)
    return {
        "destination": destination.place(),
        "last_check": checks.last(destination),
        "damage": damage
        and {"found": settings.without_secrets(damage.found), "found_at": damage.found_at},
    }


def _steps(item: Item) -> Callable[[str], None]:
    """Says each step in the log, and in the history."""

    def step(text: str) -> None:
        say(text)
        item.now(text)

    return step


def _trace_unexpected(error: Exception) -> None:
    """For one whose message does not say enough."""
    if not isinstance(error, BackupError | OSError):
        traceback.print_exception(error)


def stay_up(noted: History, state: dict[str, Any], reason: str) -> NoReturn:
    """For a service that can make no backup: compose starts one that ends again and again. Says
    so in the control plane too, and answers what is asked for there with the reason."""
    while True:
        look = noted.look(state)
        if look and look.request:
            noted.refuse(look.request, reason)
        if look and look.running and not backups.one_runs():
            noted.settle(look.running)
        time.sleep(EVERY)
