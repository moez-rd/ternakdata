"""The service by itself: a backup at each time of the schedule, and old ones removed after it."""

import os
import signal
import subprocess
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from backup.backups import Backup
from backup.retention import Retention
from backup.settings import DESTINATION, RUSTFS, WORK
from tests.conftest import RECOVERY_PASSWORD, Platform, folder_size, wait_until, write


def times(platform: Platform) -> list[str]:
    """Of the listed backups, the newest first, without the seconds."""
    return [row[0][:16] for row in platform.listed()]


def of_installation(platform: Platform, id: str) -> None:
    """Backups are made by this installation from now on."""
    write(WORK / "installation", id)


def snapshots(installation: str) -> int:
    listed = restic("snapshots", "--no-lock", "--quiet", "--tag", f"installation:{installation}")
    return listed.communicate()[0].count(b"part:")


def restic(*command: str) -> subprocess.Popen[bytes]:
    """restic as another installation runs it."""
    return subprocess.Popen(
        ["restic", *command],
        env=os.environ
        | {"RESTIC_REPOSITORY": str(DESTINATION), "RESTIC_PASSWORD": RECOVERY_PASSWORD},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )


# --- The schedule ---


def test_over_several_weeks_backups_are_made_and_the_old_ones_go(platform: Platform) -> None:
    platform.env |= {
        "BACKUP_TIMEZONE": "Asia/Jakarta",
        "BACKUP_KEEP_DAILY": "2",
        "BACKUP_KEEP_WEEKLY": "3",
    }
    # 02:00 in Jakarta is 19:00 UTC, the day before: as if in UTC, each Monday's backup would be
    # Sunday's, and of the week before.
    kept_after = {
        "Tue 2026-03-03": ["03-03"],
        "Sun 2026-03-08": ["03-08", "03-03"],
        "Mon 2026-03-09": ["03-09", "03-08"],
        "Sun 2026-03-15": ["03-15", "03-09", "03-08"],
        "Mon 2026-03-23": ["03-23", "03-15", "03-08"],
        "Tue 2026-03-31": ["03-31", "03-23", "03-15"],
    }
    platform.set_clock("2026-03-01T12:00")

    with platform.service() as service:
        service.wait_for("The next backup is made at 2026-03-02 02:00 (Asia/Jakarta)")
        for day, kept in kept_after.items():
            write(RUSTFS / "bucket" / "orders.parquet", os.urandom(20_000_000))
            here = datetime.fromisoformat(f"{day[4:]}T02:00")
            platform.set_clock(f"{here - timedelta(hours=7):%Y-%m-%dT%H:%M}")
            service.wait_for(
                f"The next backup is made at {here + timedelta(days=1):%Y-%m-%d} 02:00"
            )

            in_jakarta = [
                datetime.fromisoformat(f"{time}Z").astimezone(ZoneInfo("Asia/Jakarta"))
                for time in times(platform)
            ]
            assert [f"{time:%m-%d %H:%M}" for time in in_jakarta] == [f"{k} 02:00" for k in kept]

    # The files of three days, not of six, and nothing of the backups that are gone.
    assert 60_000_000 < folder_size(DESTINATION) < 75_000_000
    assert snapshots((WORK / "installation").read_text()) == 3 * 5
    restored = platform.restore() / "rustfs" / "bucket" / "orders.parquet"
    assert restored.read_bytes() == (RUSTFS / "bucket" / "orders.parquet").read_bytes()


def test_what_was_missed_while_the_server_was_off_is_made_once_at_the_next_start(
    platform: Platform,
) -> None:
    platform.set_clock("2026-03-02T12:00")
    with platform.service() as service:
        service.wait_for("The next backup is made at 2026-03-03 02:00 (UTC)")

    # A start before the next time makes none.
    platform.set_clock("2026-03-02T13:00")
    with platform.service() as service:
        service.wait_for("The next backup is made at 2026-03-03 02:00 (UTC)")

    platform.set_clock("2026-03-05T08:00")
    with platform.service() as service:
        service.wait_for("The backup of 2026-03-03 02:00 (UTC) was missed")
        # Not yet: after a start of the server, PostgreSQL may not answer.
        platform.set_clock("2026-03-05T08:01")
        service.wait_for("The next backup is made at 2026-03-06 02:00 (UTC)")
    assert "Backing up" not in service.log().partition("was missed")[0]

    with platform.service() as service:
        service.wait_for("The next backup is made at 2026-03-06 02:00 (UTC)")
    assert times(platform) == ["2026-03-05 08:01"]


def test_a_time_without_a_destination_or_of_another_schedule_was_not_missed(
    platform: Platform,
) -> None:
    folder = platform.env.get("BACKUP_FOLDER", os.environ["BACKUP_FOLDER"])
    platform.set_clock("2026-03-02T12:00")
    with platform.service() as service:
        service.wait_for("The next backup is made at 2026-03-03 02:00 (UTC)")
    platform.set_clock("2026-03-05T08:00")
    platform.env["BACKUP_FOLDER"] = ""
    with platform.service() as service:
        service.wait_for("Backups are off")

    platform.env["BACKUP_FOLDER"] = folder
    with platform.service() as service:
        service.wait_for("The next backup is made at 2026-03-06 02:00 (UTC)")

    platform.set_clock("2026-03-07T08:00")
    platform.env["BACKUP_SCHEDULE"] = "30 9 * * *"
    with platform.service() as service:
        service.wait_for("The next backup is made at 2026-03-07 09:30 (UTC)")


def test_one_that_fails_is_logged_and_tried_again_until_one_succeeds(platform: Platform) -> None:
    platform.env |= {"BACKUP_KEEP_DAILY": "1", "BACKUP_KEEP_WEEKLY": "0"}
    platform.set_clock("2026-03-02T12:00")
    platform.back_up()
    broken = platform.shims / "broken"
    broken.touch()
    platform.shim("pg_basebackup", before=f"[ -e {broken} ] && echo 'no connection' >&2 && exit 1")

    with platform.service() as service:
        service.wait_for("The next backup is made at 2026-03-03 02:00 (UTC)")
        platform.set_clock("2026-03-03T02:00")
        service.wait_for("The backup failed: PostgreSQL could not be copied. no connection")
        service.wait_for("It is tried again at 2026-03-03 03:00 (UTC)")
        # Until then the old one stays, though its day is over.
        assert times(platform) == ["2026-03-02 12:00"]
        platform.set_clock("2026-03-03T03:00")
        service.wait_for("It is tried again at 2026-03-03 04:00 (UTC)")

        broken.unlink()
        platform.set_clock("2026-03-03T04:00")
        service.wait_for("The next backup is made at 2026-03-04 02:00 (UTC)")
    assert times(platform) == ["2026-03-03 04:00"]


def test_one_made_by_hand_at_the_time_of_the_schedule_counts_as_that_one(
    platform: Platform,
) -> None:
    platform.set_clock("2026-03-03T01:59")
    platform.shim("pg_basebackup", before=platform.pause("by hand"))
    with platform.service() as service:
        service.wait_for("The next backup is made at 2026-03-03 02:00 (UTC)")
        by_hand = platform.start("now")
        platform.wait_for("by hand")
        platform.set_clock("2026-03-03T02:00")
        platform.resume("by hand")
        output, _ = by_hand.communicate(timeout=60)
        assert by_hand.returncode == 0, output

        platform.set_clock("2026-03-04T02:00")
        service.wait_for("The next backup is made at 2026-03-05 02:00 (UTC)")
    assert service.log().count("Backing up") == 1
    assert times(platform) == ["2026-03-04 02:00", "2026-03-03 01:59"]


def test_a_second_backup_says_that_the_scheduled_one_is_running(platform: Platform) -> None:
    platform.set_clock("2026-03-03T01:59")
    platform.shim("pg_basebackup", before=platform.pause("scheduled"))
    with platform.service() as service:
        service.wait_for("The next backup")
        platform.set_clock("2026-03-03T02:00")
        platform.wait_for("scheduled")

        assert platform.run("now") == (
            1,
            "Error: A backup or a check is running. Try again when it is done.\n",
        )

        assert (WORK / "copy").exists()
    # The service was stopped meanwhile. What it copied is not encrypted.
    assert service.process.returncode == 130
    assert not (WORK / "copy").exists()


@pytest.mark.parametrize(
    ("setting", "value", "said"),
    [
        ("BACKUP_SCHEDULE", "every day", "BACKUP_SCHEDULE in .env is wrong: it needs five fields"),
        ("BACKUP_TIMEZONE", "WIB", "BACKUP_TIMEZONE in .env is not a time zone: WIB"),
        ("BACKUP_KEEP_DAILY", "0", "BACKUP_KEEP_DAILY in .env must be a whole number from 1"),
        ("BACKUP_KEEP_WEEKLY", "a few", "BACKUP_KEEP_WEEKLY in .env must be a whole number from 0"),
        ("BACKUP_CHECK_PARTS", "300", "BACKUP_CHECK_PARTS in .env must be a whole number from 0"),
    ],
)
def test_wrong_settings_are_named_and_no_backup_is_made(
    platform: Platform, setting: str, value: str, said: str
) -> None:
    platform.env[setting] = value

    code, output = platform.run("now")
    assert (code, output.startswith(f"Error: {said}")) == (1, True), output
    with platform.service() as service:
        service.wait_for(f"Backups cannot be made: {said}")
        assert service.process.poll() is None

    assert list(DESTINATION.iterdir()) == []


# --- What is removed ---


def test_each_day_for_a_year_a_week_and_four_weeks_are_kept() -> None:
    zone = ZoneInfo("America/New_York")
    retention = Retention(daily=7, weekly=4, timezone=zone)
    left: list[Backup] = []
    # 03:30 UTC is the evening before in New York.
    first = datetime(2026, 1, 5, 3, 30, tzinfo=UTC)
    for number in range(365):
        time = first + timedelta(days=number)
        # Every tenth day one by hand too, five hours later: on the next day there.
        for hour in (0, 5) if number % 10 == 0 else (0,):
            made = Backup(f"{number}-{hour}", time + timedelta(hours=hour), "", "", {}, 0)
            left = [made, *left]
            old = retention.old(left)
            left = [backup for backup in left if backup not in old]

        days = [backup.time.astimezone(zone).date() for backup in left]
        assert len(days) == len(set(days))
        today = days[0]
        if number < 28:
            continue
        assert set(days[:7]) == {today - timedelta(days=n) for n in range(7)}
        # The Sundays that ended the last three weeks, besides today.
        monday = today - timedelta(days=today.weekday())
        sundays: set[date] = {monday - timedelta(days=1 + 7 * n) for n in range(3)}
        assert set(days) == set(days[:7]) | sundays


def test_days_without_a_backup_make_none_go_sooner() -> None:
    def backup(day: int, hour: int = 2) -> Backup:
        return Backup(f"{day}-{hour}", datetime(2026, 3, day, hour, tzinfo=UTC), "", "", {}, 0)

    found = [backup(30), backup(12, 15), backup(12), backup(11), backup(2)]

    old = Retention(daily=2, weekly=3, timezone=ZoneInfo("UTC")).old(found)

    # Of the 12th, the one made by hand in the afternoon is the newest.
    assert old == [backup(12), backup(11)]


def test_only_what_this_installation_made_is_removed(platform: Platform) -> None:
    """Also what its stopped backups left, but not what another one stores just now."""
    platform.env |= {"BACKUP_KEEP_DAILY": "1", "BACKUP_KEEP_WEEKLY": "0"}
    for installation in ("another", "this"):
        of_installation(platform, installation)
        platform.set_clock("2026-03-02T02:00")
        platform.back_up()
        platform.shim("pg_basebackup", before="kill -9 0")
        assert platform.run("now")[0] == -signal.SIGKILL
        (platform.shims / "pg_basebackup").unlink()
    assert (snapshots("another"), snapshots("this")) == (7, 7)

    platform.set_clock("2026-03-04T02:00")
    output = platform.back_up()

    assert "Removed the backup of 2026-03-02 02:00:00 UTC" in output
    assert (snapshots("another"), snapshots("this")) == (7, 5)
    assert [(row[0][:10], row[2].strip()) for row in platform.listed()] == [
        ("2026-03-04", "this"),
        ("2026-03-02", "another"),
    ]


def test_data_of_a_backup_that_was_killed_in_its_first_minutes_goes(platform: Platform) -> None:
    """No snapshot names it yet."""
    platform.back_up()
    large = RUSTFS / "bucket" / "large.parquet"
    write(large, os.urandom(300_000_000))
    before = folder_size(DESTINATION)
    # Each time restic removes the locks of killed ones, as it does once they are old.
    platform.shim("restic", when="unlock*", before='set -- "$@" --remove-all')
    killed = platform.start("now")
    wait_until(lambda: folder_size(DESTINATION) - before > 40_000_000)
    os.killpg(killed.pid, signal.SIGKILL)
    killed.wait()
    large.unlink()
    assert folder_size(DESTINATION) - before > 40_000_000

    platform.back_up()

    # Not all of what is left over is of the killed one: the new backup's copy of PostgreSQL also
    # has the databases of other test runs that use the same server, about 17 MB more.
    assert folder_size(DESTINATION) - before < 30_000_000


@contextmanager
def storing() -> Generator[None]:
    """Another installation stores something."""
    other = restic("backup", "--stdin")
    locks = DESTINATION / "locks"
    wait_until(lambda: any(locks.iterdir()))
    yield
    other.communicate(b"something")
    assert other.returncode == 0


def test_nothing_is_removed_while_another_installation_stores(platform: Platform) -> None:
    platform.env |= {"BACKUP_KEEP_DAILY": "1", "BACKUP_KEEP_WEEKLY": "0"}
    platform.changes |= {"restic.LOOK_AGAIN": "0.1", "restic.WAIT_TO_REMOVE": "2"}
    platform.set_clock("2026-03-02T02:00")
    platform.back_up()
    platform.set_clock("2026-03-03T02:00")
    with storing():
        output = platform.back_up()

        assert "Waiting for the backup destination: another installation uses it" in output
        assert "The backup is made, but it could not be checked, so no old one is removed" in output
        assert times(platform) == ["2026-03-03 02:00", "2026-03-02 02:00"]

    platform.set_clock("2026-03-04T02:00")
    platform.back_up()
    assert times(platform) == ["2026-03-04 02:00"]


def test_a_backup_waits_while_another_installation_removes(platform: Platform) -> None:
    platform.changes |= {"restic.LOOK_AGAIN": "0.1"}
    platform.back_up()
    other = restic("prune")
    wait_until(lambda: any((DESTINATION / "locks").iterdir()))
    other.send_signal(signal.SIGSTOP)
    assert other.poll() is None

    with (platform.shims / "output").open("w") as output:
        backup = platform.start("now", stdout=output)
        said = (platform.shims / "output").read_text
        wait_until(lambda: "Waiting for the backup destination" in said())
        other.send_signal(signal.SIGCONT)
        assert backup.wait(timeout=60) == 0, said()

    other.communicate()
    assert other.returncode == 0
    assert len(platform.listed()) == 1
