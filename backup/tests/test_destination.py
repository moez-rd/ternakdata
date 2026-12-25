"""What `now` and `list` say about the destination, and what they leave alone."""

import os
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from backup.settings import DESTINATION
from tests.conftest import Platform, write

FOLDER = os.environ["BACKUP_FOLDER"]


def contents(folder: Path) -> dict[str, bytes]:
    return {str(path): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def test_list_shows_time_version_and_size_with_the_newest_first(platform: Platform) -> None:
    for day, version in (("2026-03-02", "sha-1111111"), ("2026-03-03", "local-2222222-dirty")):
        platform.env["TERNAKDATA_VERSION"] = version
        platform.back_up(day)

    rows = platform.listed()

    assert [row[1].strip() for row in rows] == ["local-2222222-dirty", "sha-1111111"]
    assert rows[0][0] > rows[1][0]
    # PostgreSQL with its four databases, and one segment of its log.
    assert all(40 < float(row[-1].removesuffix(" MiB")) < 100 for row in rows)


def test_an_empty_folder_has_no_backups_and_list_leaves_it_empty(platform: Platform) -> None:
    assert platform.listed() == []
    assert contents(DESTINATION) == {}


@pytest.mark.parametrize("command", ["now", "list"])
def test_backups_of_another_recovery_password_are_refused_and_left_alone(
    platform: Platform, command: str
) -> None:
    platform.back_up()
    before = contents(DESTINATION)
    right = platform.env["RESTIC_PASSWORD"]
    platform.env["RESTIC_PASSWORD"] = "another-password"

    code, output = platform.run(command)

    assert code == 1
    assert f"The backups in {FOLDER} were made with another recovery password" in output
    assert contents(DESTINATION) == before
    platform.env["RESTIC_PASSWORD"] = right
    assert len(platform.listed()) == 1


@pytest.mark.parametrize("command", ["now", "list"])
def test_a_folder_with_other_files_is_refused_and_left_alone(
    platform: Platform, command: str
) -> None:
    write(DESTINATION / "photos" / "cow.jpg", "a cow")

    code, output = platform.run(command)

    assert code == 1
    assert f"{FOLDER} holds other files, and no backups" in output
    assert contents(DESTINATION) == {str(DESTINATION / "photos" / "cow.jpg"): b"a cow"}


def test_a_folder_that_lost_its_backups_is_not_started_over(platform: Platform) -> None:
    """A disk that is not attached: its folder is there, and empty."""
    platform.back_up()
    for entry in DESTINATION.iterdir():
        shutil.rmtree(entry) if entry.is_dir() else entry.unlink()

    code, output = platform.run("now")

    assert code == 1
    assert f"{FOLDER} is empty, but held backups before" in output
    assert contents(DESTINATION) == {}

    # Another folder is a new start.
    platform.env["BACKUP_FOLDER"] = "/mnt/disk/other"
    platform.back_up()


def test_a_folder_that_cannot_be_written_to_is_named(
    platform: Platform, only_root_writes: None
) -> None:
    code, output = platform.run("now", user=1000)

    assert (code, output.splitlines()[-1]) == (
        1,
        f"Error: {FOLDER} cannot be written to: Permission denied",
    )


@pytest.fixture
def only_root_writes() -> Iterator[None]:
    DESTINATION.chmod(0o755)
    yield
    DESTINATION.chmod(0o1777)
