"""A backup that does not reach its end does not count, and is no trouble to the next one."""

import os
import signal
import time

import pytest

from backup.settings import DESTINATION, RUSTFS, WORK
from tests.conftest import Platform, folder_size, write


@pytest.mark.parametrize("program", ["pg_basebackup", "pg_verifybackup"])
def test_a_killed_backup_is_not_listed_and_the_next_one_uses_what_it_stored(
    platform: Platform, program: str
) -> None:
    write(RUSTFS / "bucket" / "large.parquet", os.urandom(40_000_000))
    platform.shim(program, before="kill -9 0")

    code, _ = platform.run("now")

    assert code == -signal.SIGKILL
    assert platform.listed() == []

    stored = folder_size(DESTINATION)
    assert stored > 40_000_000
    (platform.shims / program).unlink()
    platform.back_up()
    assert folder_size(DESTINATION) - stored < 10_000_000
    assert len(platform.listed()) == 1


def test_a_stopped_backup_leaves_nothing_that_is_not_encrypted(platform: Platform) -> None:
    platform.shim("pg_verifybackup", before=platform.pause("copied"))
    backup = platform.start("now")
    platform.wait_for("copied")
    assert (WORK / "copy" / "postgres" / "PG_VERSION").exists()

    # As tini passes on what `docker stop` sends.
    os.killpg(backup.pid, signal.SIGTERM)
    output, _ = backup.communicate(timeout=10)

    assert backup.returncode == 130
    assert "Stopped. The next backup uses what this one stored" in output
    assert not (WORK / "copy").exists()
    assert platform.listed() == []


def test_a_damaged_copy_of_postgresql_does_not_count(platform: Platform) -> None:
    platform.back_up()
    platform.shim("pg_basebackup", after=f"echo damage >> {WORK}/copy/postgres/global/pg_control")

    code, output = platform.run("now")

    assert code == 1
    assert "The copy of PostgreSQL is damaged" in output
    assert "pg_control" in output
    assert len(platform.listed()) == 1


def test_only_one_backup_runs_at_a_time(platform: Platform) -> None:
    platform.shim("pg_basebackup", before=platform.pause("first"))
    first = platform.start("now")
    platform.wait_for("first")

    started = time.monotonic()
    code, output = platform.run("now")

    refused = "Error: A backup or a check is running. Try again when it is done.\n"
    assert (code, output) == (1, refused)
    assert time.monotonic() - started < 5
    platform.resume("first")
    first.communicate(timeout=60)
    assert first.returncode == 0
    assert len(platform.listed()) == 1
