"""Puts backups back with the commands that scripts/restore.sh runs, and looks at what came back."""

import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

from backup import env_file
from backup.restore import RESTORED
from backup.settings import DESTINATION, INSTALL, POSTGRES, RUSTFS, WORK
from tests.conftest import RECOVERY_PASSWORD, Platform, empty, postgres_on, sql, write

UNFINISHED_ENV = RESTORED / ".env.restoring"
COMPOSE = """\
name: ternakdata
services:
  postgres:
    ports:
      - "127.0.0.1:${POSTGRES_PORT:-5432}:5432"
  control-plane:
    ports:
      - "${CONTROL_PLANE_BIND:-127.0.0.1}:${CONTROL_PLANE_PORT:-8000}:8000"
      # - "9999:9999"
"""


def look(platform: Platform, choice: str = "newest") -> dict[str, list[str]]:
    """What `look` says: {"address": ["5432 127.0.0.1 POSTGRES_PORT -", …], …}."""
    code, output = platform.run("restore", "look", choice)
    assert code == 0, output
    found: dict[str, list[str]] = {}
    for line in output.splitlines():
        what, _, value = line.partition(" ")
        found.setdefault(what, []).append(value)
    return found


def restore(platform: Platform, choice: str = "newest") -> str:
    (id,) = look(platform, choice)["id"]
    code, output = platform.run("restore", "data", id)
    assert code == 0, output
    return output


def new_server() -> None:
    """All that is left of the old server is the backup destination."""
    empty(RUSTFS, INSTALL, WORK)


def tree(folder: Path) -> dict[str, tuple[int, int, str | None]]:
    """The owner, rights and content of every file and folder, and of the folder itself."""
    return {
        str(path.relative_to(folder)): (
            path.stat().st_uid,
            path.stat().st_mode,
            path.read_text() if path.is_file() else None,
        )
        for path in [folder, *folder.rglob("*")]
    }


def test_the_files_and_postgres_come_back_as_they_were(platform: Platform) -> None:
    sql("DROP TABLE IF EXISTS tables; CREATE TABLE tables (file text)")
    sql("INSERT INTO tables VALUES ('orders.parquet')")
    write(RUSTFS / "bucket" / "no" / "rights.parquet", "only its owner reads it")
    for path in [RUSTFS, *RUSTFS.rglob("*")]:
        path.chmod(0o750 if path.is_dir() else 0o640)
        os.chown(path, 10001, 10001)
    (RUSTFS / "bucket" / "no" / "rights.parquet").chmod(0o600)
    before = tree(RUSTFS)
    platform.back_up()
    new_server()

    output = restore(platform)

    assert tree(RUSTFS) == before
    with postgres_on(POSTGRES) as restored:
        assert restored("SELECT file FROM tables") == "orders.parquet"
    assert RECOVERY_PASSWORD not in output


def test_of_a_file_that_changed_during_the_backup_the_last_copy_comes_back(
    platform: Platform,
) -> None:
    write(RUSTFS / "bucket" / "changed", "one")
    write(RUSTFS / "bucket" / "deleted", "still needed")
    platform.shim(
        "pg_basebackup",
        after=f"printf two > {RUSTFS}/bucket/changed; rm {RUSTFS}/bucket/deleted",
    )
    platform.back_up()
    new_server()

    restore(platform)

    assert (RUSTFS / "bucket" / "changed").read_text() == "two"
    assert (RUSTFS / "bucket" / "deleted").read_text() == "still needed"


def test_an_older_backup_can_be_chosen(platform: Platform) -> None:
    platform.back_up()
    time.sleep(1)  # A backup is chosen by its time, to the second.
    write(RUSTFS / "bucket" / "orders.parquet", "later orders")
    platform.back_up()
    (newest, *_), (oldest, *_) = platform.listed()
    code, output = platform.run("restore", "list")
    assert code == 0
    assert newest in output.splitlines()[1]
    assert look(platform)["time"] == [newest]
    new_server()

    restore(platform, oldest)

    assert (RUSTFS / "bucket" / "orders.parquet").read_text() == "the orders"


# --- What it refuses, and what it leaves then ---


@pytest.mark.parametrize("volume", [RUSTFS, POSTGRES])
def test_volumes_that_hold_data_are_left_as_they_are(platform: Platform, volume: Path) -> None:
    platform.back_up()
    (id,) = look(platform)["id"]
    empty(RUSTFS)
    write(volume / "in-use", "of another platform")

    code, output = platform.run("restore", "data", id)

    assert code == 1
    assert "holds data already. Nothing was changed." in output
    assert [path.name for path in [*RUSTFS.iterdir(), *POSTGRES.iterdir()]] == ["in-use"]


def test_a_backup_of_another_kind_of_processor_is_refused(platform: Platform) -> None:
    # The kernel then says that this is a machine of 32 bits.
    subprocess.run(["setarch", "i686", "backup", "now"], env=os.environ | platform.env, check=True)

    code, output = platform.run("restore", "look", "newest")

    assert code == 1
    assert "another kind of processor (i686)" in output


def test_a_wrong_password_has_an_exit_code_of_its_own(platform: Platform) -> None:
    platform.back_up()
    platform.env["RESTIC_PASSWORD"] = "a-typo"

    for command in (["list"], ["look", "newest"], ["install", "id"], ["data", "id"]):
        empty(RUSTFS)
        code, output = platform.run("restore", *command)

        assert (code, output) == (
            3,
            "Error: The backups in /mnt/disk/backups were made with another recovery password.\n",
        )
        assert not RESTORED.exists()
        assert not any(RUSTFS.iterdir())


def test_a_folder_without_backups_is_refused(platform: Platform) -> None:
    code, output = platform.run("restore", "list")
    assert (code, output) == (1, "Error: /mnt/disk/backups is empty: it holds no backups.\n")

    write(DESTINATION / "holiday.jpg", "a photo")
    code, output = platform.run("restore", "list")
    assert (code, output) == (1, "Error: /mnt/disk/backups holds other files, and no backups.\n")


def test_a_backup_that_did_not_finish_is_none(platform: Platform) -> None:
    platform.shim("pg_verifybackup", after="exit 1")
    assert platform.run("now")[0] == 1

    code, output = platform.run("restore", "list")

    assert (code, output) == (1, "Error: /mnt/disk/backups holds no complete backup.\n")


def test_a_time_without_a_backup_is_refused(platform: Platform) -> None:
    platform.back_up()

    code, output = platform.run("restore", "look", "2020-01-01 00:00:00 UTC")

    assert code == 1
    assert "holds no backup of 2020-01-01 00:00:00 UTC" in output


def test_a_backup_larger_than_the_disk_is_refused(platform: Platform) -> None:
    platform.back_up()
    (platform.shims / "restic").write_text(
        f'#!/bin/sh\n{shutil.which("restic")} "$@" | '
        'sed \'s/"total_bytes_processed":[0-9]*/"total_bytes_processed":3000000000000000/g\'\n'
    )
    (platform.shims / "restic").chmod(0o755)

    code, output = platform.run("restore", "look", "newest")

    assert code == 1
    assert "The backup needs 8185.5 TiB on the disk that holds Docker's data" in output


def test_a_restore_that_was_killed_is_not_taken_up_again(platform: Platform) -> None:
    platform.back_up()
    (id,) = look(platform)["id"]
    new_server()
    platform.shim("restic", when='*"--target / "*', after=platform.pause("first files back"))
    killed = platform.start("restore", "data", id)
    platform.wait_for("first files back")
    os.killpg(killed.pid, signal.SIGKILL)
    killed.communicate()
    (platform.shims / "restic").unlink()

    code, output = platform.run("restore", "data", id)

    assert code == 1
    assert "The volume of RustFS holds data already" in output
    # So PostgreSQL has nothing to start with, but its own empty start.
    assert not any(POSTGRES.iterdir())


# --- What it says of a backup ---


def test_look_says_what_the_restored_platform_needs(platform: Platform) -> None:
    write(INSTALL / "compose.yaml", COMPOSE)
    write(
        INSTALL / "examples" / "shop.yaml",
        'services:\n  shop:\n    ports: \n      - "8080:80" # fixed\n',
    )
    write(INSTALL / ".env", "TERNAKDATA_IMAGE_TAG=latest\nPOSTGRES_PORT=5433 # taken\n")
    platform.env |= {
        "TERNAKDATA_VERSION": "sha-abc1234",
        "COMPOSE_FILE": "compose.yaml,examples/shop.yaml",
    }
    platform.back_up()

    found = look(platform)

    assert found.pop("id") != found["time"]
    assert found == {
        "time": [platform.listed()[0][0]],
        # The published images of that version, whatever `latest` is today.
        "version": ["sha-abc1234"],
        "tag": ["sha-abc1234"],
        "project": ["ternakdata"],
        "address": [
            "5433 127.0.0.1 POSTGRES_PORT -",
            "8000 127.0.0.1 CONTROL_PLANE_PORT CONTROL_PLANE_BIND",
            "8080 0.0.0.0 - -",
        ],
    }


@pytest.mark.parametrize(
    ("version", "says"),
    [
        (
            "local-abc1234",
            [
                "from commit abc1234.",
                "  git checkout abc1234\n",
                "  TERNAKDATA_COMMIT=abc1234 docker compose --env-file .env.example build",
            ],
        ),
        (
            "local-abc1234-dirty",
            [
                "  git checkout abc1234\n",
                "  TERNAKDATA_COMMIT=abc1234-dirty docker compose --env-file .env.example build",
                "changes that were not committed",
            ],
        ),
        (
            "local",
            ["without saying from which\ncommit", "  docker compose --env-file .env.example build"],
        ),
    ],
)
def test_of_images_built_locally_look_says_which_commit_they_need(
    platform: Platform, version: str, says: list[str]
) -> None:
    write(INSTALL / "compose.yaml", COMPOSE)
    write(INSTALL / ".env", "COMPOSE_PROJECT_NAME=lab\n")
    platform.env["TERNAKDATA_VERSION"] = version
    platform.back_up()

    found = look(platform)

    assert (found["version"], found["tag"], found["project"]) == ([version], ["latest"], ["lab"])
    how = "\n".join(found["build"])
    for text in says:
        assert text in how


# --- .env ---


def test_the_install_files_come_back_fit_for_the_new_server(platform: Platform) -> None:
    write(INSTALL / "compose.yaml", COMPOSE)
    write(INSTALL / "examples" / "shop.yaml", "services: {}\n")
    write(
        INSTALL / ".env",
        """\
# The keys.
SECRETS_ENCRYPTION_KEY=the-encryption-key
TERNAKDATA_IMAGE_TAG=latest
POSTGRES_PORT=5432
BACKUP_FOLDER=/old/server
BACKUP_S3_ENDPOINT=https://s3.example.com
BACKUP_RECOVERY_PASSWORD=typed-with-quotes
""",
    )
    platform.env["COMPOSE_FILE"] = "compose.yaml,examples/shop.yaml"
    platform.back_up()
    (id,) = look(platform)["id"]
    new_server()

    code, output = platform.run(
        "restore", "install", id, "TERNAKDATA_IMAGE_TAG=sha-abc1234", "POSTGRES_PORT=6432"
    )

    assert (code, output) == (0, "")
    assert (RESTORED / "compose.yaml").read_text() == COMPOSE
    assert (
        UNFINISHED_ENV.read_text()
        == f"""\
# The keys.
SECRETS_ENCRYPTION_KEY=the-encryption-key
TERNAKDATA_IMAGE_TAG='sha-abc1234'
POSTGRES_PORT='6432'
BACKUP_FOLDER='/mnt/disk/backups'
BACKUP_S3_ENDPOINT=''
BACKUP_RECOVERY_PASSWORD='{RECOVERY_PASSWORD}'
"""
    )
    # With .env itself, compose would start from here before the data is back.
    assert {path: rights for path, (_, rights, _) in tree(RESTORED).items()} == {
        ".": 0o40700,
        ".env.restoring": 0o100600,
        "compose.yaml": 0o100600,
        "examples": 0o40700,
        "examples/shop.yaml": 0o100600,
    }


def test_env_is_read_as_compose_reads_it() -> None:
    text = r"""
# COMMENTED=1
PLAIN=a value   # a comment
HASH=a#b
export EXPORTED=1
EMPTY=
ONLY_COMMENT= # nothing
SINGLE='a "$b" # c' # a comment
DOUBLE="a \"\$b\" # c" # a comment
TWICE=first
TWICE=last
"""
    assert env_file.read(text) == {
        "PLAIN": "a value",
        "HASH": "a#b",
        "EXPORTED": "1",
        "EMPTY": "",
        "ONLY_COMMENT": "",
        "SINGLE": 'a "$b" # c',
        "DOUBLE": 'a "$b" # c',
        "TWICE": "last",
    }


@pytest.mark.parametrize("value", ["plain", "", "it's", 'a "b" $c ${d} \\e # f\'', "'"])
def test_any_value_written_to_env_is_read_back(value: str) -> None:
    text = env_file.change("A=1\nB=2\nA=3\n# C=4\n", {"A": value, "C": value})

    assert env_file.read(text) == {"A": value, "B": "2", "C": value}
    assert text.splitlines()[1:3] == ["B=2", "# C=4"]


# --- Which installation made a backup ---


def test_a_restored_installation_has_an_id_of_its_own(platform: Platform) -> None:
    def installations() -> list[str]:
        return [row[2] for row in platform.listed()]

    platform.back_up()
    platform.back_up()
    (old, again) = installations()
    assert old == again
    new_server()
    restore(platform)
    write(INSTALL / ".env", "")
    write(INSTALL / "compose.yaml", "name: ternakdata\n")

    platform.back_up()

    assert sorted(installations()) != [old] * 3
    assert installations().count(old) == 2
