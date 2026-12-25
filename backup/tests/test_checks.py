"""Damage at the destination is found, and nothing is removed once it is."""

import os
import re
from pathlib import Path

import pytest

from backup.settings import DESTINATION, RUSTFS, WORK
from tests.conftest import Platform, write

KEEP_ONE = {"BACKUP_KEEP_DAILY": "1", "BACKUP_KEEP_WEEKLY": "0"}


def stored() -> dict[str, bytes]:
    """What the destination holds, but for restic's locks."""
    return {
        str(file.relative_to(DESTINATION)): file.read_bytes()
        for file in DESTINATION.rglob("*")
        if file.is_file() and file.parent.name != "locks"
    }


def a_pack() -> Path:
    """The largest file of the data."""
    return max((DESTINATION / "data").rglob("*/*"), key=lambda file: file.stat().st_size)


def change(file: Path) -> bytes:
    """Changes some bytes of a file, not its size. Gives what it was."""
    was = file.read_bytes()
    changed = bytearray(was)
    middle = len(was) // 2
    changed[middle : middle + 100] = bytes(byte ^ 255 for byte in changed[middle : middle + 100])
    file.chmod(0o600)
    file.write_bytes(changed)
    return was


def parts_read(log: str) -> list[str]:
    return re.findall(r"Reading part (\d+ of \d+)", log)


def test_each_backup_is_checked_and_a_check_changes_nothing(platform: Platform) -> None:
    assert platform.run("check") == (0, f"No backups in {platform.destination} yet\n")

    output = platform.back_up()
    assert "Checking the backups" in output
    # One made by hand reads no data again.
    assert not parts_read(output)

    before = stored()
    for command in (["check"], ["check", "--read-all"]):
        code, output = platform.run(*command)
        assert code == 0, output
        assert output.endswith("No damage found\n")
    assert stored() == before


@pytest.mark.parametrize("damage", ["missing", "shorter"])
def test_a_file_that_is_missing_or_cut_short_fails_the_check_and_nothing_is_removed(
    platform: Platform, damage: str
) -> None:
    platform.env |= KEEP_ONE
    platform.back_up("2026-03-02")
    pack = a_pack()
    if damage == "missing":
        pack.unlink()
    else:
        pack.chmod(0o600)
        os.truncate(pack, 100)
    before = stored()

    code, output = platform.run("check")
    assert code == 1, output
    assert "Error: The check found damage in the backups in" in output
    assert pack.name in output
    assert ("does not exist" if damage == "missing" else "unexpected file size") in output
    assert stored() == before

    platform.set_clock("2026-03-03T02:00")
    code, output = platform.run("now")
    assert code == 1, output
    assert "The backup of 2026-03-03 02:00:00 UTC is complete" in output
    assert "Error: The backup is made, but old ones are kept: The check found damage" in output
    assert "Removing old backups" not in output
    # Both count, and each file that was there still is.
    assert len(platform.listed()) == 2
    assert before.items() <= stored().items()


def test_changed_content_is_found_by_reading_and_old_ones_stay_until_all_reads_well(
    platform: Platform,
) -> None:
    platform.env |= KEEP_ONE
    write(RUSTFS / "bucket" / "large.parquet", os.urandom(30_000_000))
    platform.back_up("2026-03-02")
    pack = a_pack()
    was = change(pack)

    # Its size is right.
    code, output = platform.run("check")
    assert code == 0, output

    code, output = platform.run("check", "--read-all")
    assert code == 1, output
    assert "The check found damage" in output
    assert pack.name in output

    # A check without reading cannot say that it is gone.
    code, output = platform.run("check")
    assert code == 1, output
    assert "Only one that reads all data, with --read-all" in output
    platform.set_clock("2026-03-03T02:00")
    code, output = platform.run("now")
    assert (code, "old ones are kept" in output) == (1, True), output
    assert len(platform.listed()) == 2

    pack.write_bytes(was)
    code, output = platform.run("check", "--read-all")
    assert code == 0, output
    platform.back_up("2026-03-04")
    assert len(platform.listed()) == 1


def test_each_backup_of_the_schedule_reads_the_next_part_also_after_a_restart(
    platform: Platform,
) -> None:
    platform.env["BACKUP_CHECK_PARTS"] = "3"
    platform.set_clock("2026-03-01T12:00")
    log = ""
    # With days without a backup between them, and a service of its own for each two.
    for days in (("02", "03"), ("07", "08")):
        with platform.service() as service:
            service.wait_for("The next backup is made at")
            for day in days:
                platform.set_clock(f"2026-03-{day}T02:00")
                service.wait_for(f"The next backup is made at 2026-03-{int(day) + 1:02} 02:00")
            log += service.log()
        # One by hand in between reads nothing, and does not move on.
        platform.back_up()

    assert parts_read(log) == ["1 of 3", "2 of 3", "3 of 3", "1 of 3"]


def test_damage_is_found_within_one_round_of_the_parts_and_named_every_day_after(
    platform: Platform,
) -> None:
    platform.env |= KEEP_ONE | {"BACKUP_CHECK_PARTS": "3"}
    platform.set_clock("2026-03-01T12:00")
    platform.back_up()
    change(a_pack())

    with platform.service() as service:
        service.wait_for("The next backup is made at 2026-03-02 02:00")
        for day in (2, 3, 4):
            platform.set_clock(f"2026-03-0{day}T02:00")
            # Damage is not a failed backup: no try again in an hour.
            service.wait_for(f"The next backup is made at 2026-03-0{day + 1} 02:00")
        found = service.log().count("old ones are kept: The check found damage")
        assert found >= 1
        platform.set_clock("2026-03-05T02:00")
        service.wait_for("old ones are kept: The check found damage")
    assert "The backup failed" not in service.log()


def test_a_part_that_could_not_be_read_is_read_by_the_next_backup(platform: Platform) -> None:
    platform.set_clock("2026-03-01T12:00")
    broken = platform.shims / "broken"
    broken.touch()
    platform.shim(
        "restic",
        when="*--read-data-subset=*",
        before=f"[ -e {broken} ] && echo 'no connection' >&2 && exit 1",
    )

    with platform.service() as service:
        service.wait_for("The next backup is made at 2026-03-02 02:00")
        platform.set_clock("2026-03-02T02:00")
        service.wait_for("a part could not be read again. The next backup reads it. no connection")
        service.wait_for("The next backup is made at 2026-03-03 02:00")
        broken.unlink()
        platform.set_clock("2026-03-03T02:00")
        service.wait_for("The next backup is made at 2026-03-04 02:00")

    assert parts_read(service.log()) == ["1 of 7", "1 of 7"]
    assert (WORK / "part").read_text() == "1"


def test_without_parts_nothing_is_read_again(platform: Platform) -> None:
    platform.env["BACKUP_CHECK_PARTS"] = "0"
    platform.set_clock("2026-03-01T12:00")
    with platform.service() as service:
        service.wait_for("The next backup is made at 2026-03-02 02:00")
        platform.set_clock("2026-03-02T02:00")
        service.wait_for("The next backup is made at 2026-03-03 02:00")
    assert "Checking the backups" in service.log()
    assert not parts_read(service.log())


def test_a_backup_and_a_check_do_not_run_at_once(platform: Platform) -> None:
    refused = (1, "Error: A backup or a check is running. Try again when it is done.\n")
    platform.set_clock("2026-03-02T12:00")
    platform.back_up()
    platform.shim("restic", when="*check*", before=platform.pause("checking"))

    with platform.service() as service:
        service.wait_for("The next backup is made at 2026-03-03 02:00")
        check = platform.start("check")
        platform.wait_for("checking")
        assert platform.run("now") == refused
        assert platform.run("check") == refused
        # The backup of the schedule waits for the check.
        platform.set_clock("2026-03-03T02:00")
        platform.resume("checking")
        output, _ = check.communicate(timeout=60)
        assert check.returncode == 0, output
        service.wait_for("The next backup is made at 2026-03-04 02:00")

    platform.shim("pg_basebackup", before=platform.pause("backing up"))
    backup = platform.start("now")
    platform.wait_for("backing up")
    assert platform.run("check") == refused
    platform.resume("backing up")
    output, _ = backup.communicate(timeout=60)
    assert backup.returncode == 0, output
