"""What a backup holds, and that it holds together although the platform changes meanwhile."""

import json
import os
import platform as machine
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from backup.settings import DESTINATION, INSTALL, RUSTFS, WORK
from tests.conftest import RECOVERY_PASSWORD, Platform, folder_size, sql, write


def files(folder: Path) -> set[str]:
    return {str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file()}


def write_table(name: str, file: str) -> None:
    """As an engine writes a table: its new file, then the row that names it, and then the
    old file goes."""
    old = sql(f"SELECT file FROM tables WHERE name = '{name}'")
    write(RUSTFS / "bucket" / file, f"data of {file}")
    sql(
        f"INSERT INTO tables VALUES ('{name}', '{file}') "
        "ON CONFLICT (name) DO UPDATE SET file = excluded.file"
    )
    if old:
        (RUSTFS / "bucket" / old).unlink()


def test_every_table_finds_its_file_although_all_files_change_during_the_backup(
    platform: Platform, restored_postgres: Callable[[str], str]
) -> None:
    """PostgreSQL is copied between two copies of the files, right after a first, long one."""
    sql("DROP TABLE IF EXISTS tables; CREATE TABLE tables (name text PRIMARY KEY, file text)")
    for name in ("early", "middle", "late"):
        write_table(name, f"{name}-1")
    platform.shim("restic", when="*part:files-1*", after=platform.pause("first copy done"))
    platform.shim(
        "pg_basebackup",
        before=platform.pause("before postgres"),
        after=platform.pause("after postgres"),
    )

    backup = platform.start("now")
    platform.wait_for("first copy done")
    write_table("middle", "middle-2")
    platform.resume("first copy done")
    platform.wait_for("before postgres")
    write_table("late", "late-2")
    platform.resume("before postgres")
    platform.wait_for("after postgres")
    for name in ("early", "middle"):
        write_table(name, f"{name}-3")
    platform.resume("after postgres")
    output, _ = backup.communicate(timeout=60)
    assert backup.returncode == 0, output

    rows = restored_postgres("SELECT name, file FROM tables ORDER BY name").splitlines()
    # early-1 is only in the first two copies, middle-2 in the second, late-2 in the third.
    assert rows == ["early|early-1", "late|late-2", "middle|middle-2"]
    for row in rows:
        file = row.partition("|")[2]
        assert (platform.restored / "rustfs" / "bucket" / file).read_text() == f"data of {file}"


def test_a_backup_holds_all_databases(
    platform: Platform, restored_postgres: Callable[[str], str]
) -> None:
    platform.back_up()

    databases = restored_postgres("SELECT datname FROM pg_database").split()
    assert {"ternakdata", "lakekeeper", "openfga"} <= set(databases)


def test_a_backup_holds_the_files_without_rustfs_trash(platform: Platform) -> None:
    write(RUSTFS / ".rustfs.sys" / "tmp" / ".trash" / "deleted", "deleted")
    write(RUSTFS / "bucket" / "tmp" / "kept", "kept")

    platform.back_up()

    assert files(platform.restore() / "rustfs") == {
        ".rustfs.sys/format.json",
        "bucket/orders.parquet",
        "bucket/tmp/kept",
    }


def test_of_the_install_folder_a_backup_holds_env_and_the_named_compose_files(
    platform: Platform,
) -> None:
    for name in ("examples/shop/compose.yaml", "examples/idp/compose.yaml", "notes.txt"):
        write(INSTALL / name, name)
    # As someone on Windows may write it.
    platform.env["COMPOSE_FILE"] = r"compose.yaml,examples\shop\compose.yaml"
    # A link: a backup needs the file.
    (INSTALL / ".env").rename(INSTALL / "real.env")
    (INSTALL / ".env").symlink_to("real.env")

    platform.back_up()

    install = platform.restore() / "install"
    assert files(install) == {".env", "compose.yaml", "examples/shop/compose.yaml"}
    assert (install / ".env").read_text() == "SECRETS_ENCRYPTION_KEY=the-encryption-key\n"


def test_without_compose_file_a_backup_holds_the_files_compose_reads_itself(
    platform: Platform,
) -> None:
    write(INSTALL / "compose.override.yaml", "services: {}")

    platform.back_up()

    assert files(platform.restore() / "install") == {
        ".env",
        "compose.yaml",
        "compose.override.yaml",
    }


def test_a_compose_file_outside_the_install_folder_stops_the_backup(platform: Platform) -> None:
    platform.env["COMPOSE_FILE"] = "compose.yaml,../other/compose.yaml"

    code, output = platform.run("now")

    assert code == 1
    assert "../other/compose.yaml is not a file of the install folder" in output
    assert files(DESTINATION) == set()


def test_the_manifest_says_what_a_restore_needs(platform: Platform) -> None:
    platform.env["TERNAKDATA_VERSION"] = "sha-abc1234"
    before = datetime.now(UTC).replace(microsecond=0)

    platform.back_up()

    manifest = json.loads((platform.restore() / "manifest.json").read_text())
    assert before <= datetime.fromisoformat(manifest.pop("time")) <= datetime.now(UTC)
    assert manifest == {
        "ternakdata_version": "sha-abc1234",
        "architecture": {"x86_64": "amd64", "aarch64": "arm64"}[machine.machine()],
        "postgres_version": sql("SHOW server_version").split()[0],
        "rustfs_version": os.environ["RUSTFS_IMAGE"].split(":")[1],
    }


def test_files_that_vanish_while_they_are_copied_are_no_error(platform: Platform) -> None:
    def churn() -> None:
        """Makes and deletes folders of files as fast as it can."""
        number = 0
        while not done.is_set():
            folder = RUSTFS / "bucket" / f"run-{number % 50}"
            for name in range(20):
                write(folder / str(name) / "xl.meta", os.urandom(100))
            for name in range(20):
                (folder / str(name) / "xl.meta").unlink()
                (folder / str(name)).rmdir()
            folder.rmdir()
            number += 1

    done = threading.Event()
    writer = threading.Thread(target=churn)
    writer.start()
    try:
        platform.back_up()
    finally:
        done.set()
        writer.join()

    assert "bucket/orders.parquet" in files(platform.restore() / "rustfs")


def test_a_file_that_cannot_be_read_stops_the_backup(platform: Platform) -> None:
    write(RUSTFS / "bucket" / "locked.parquet", "locked")
    (RUSTFS / "bucket" / "locked.parquet").chmod(0)

    not_root = {"user": 1000}  # Root reads everything.
    code, output = platform.run("now", **not_root)

    assert code == 1
    assert "/rustfs/bucket/locked.parquet" in output
    assert "permission denied" in output
    assert platform.listed(**not_root) == []


def test_a_second_backup_sends_only_what_changed(platform: Platform) -> None:
    write(RUSTFS / "bucket" / "large.parquet", os.urandom(40_000_000))
    platform.back_up("2026-03-02")
    first = folder_size(DESTINATION)
    write(RUSTFS / "bucket" / "small.parquet", os.urandom(1_000_000))

    platform.back_up("2026-03-03")

    assert first > 40_000_000
    assert 1_000_000 < folder_size(DESTINATION) - first < 5_000_000
    assert len(platform.listed()) == 2


def test_nobody_reads_a_backup_or_a_secret_without_the_recovery_password(
    platform: Platform,
) -> None:
    # What every program of the service was started with.
    platform.shim("pg_basebackup", before=f"cat /proc/*/cmdline > {platform.shims}/arguments")

    output = platform.back_up()

    secrets = [RECOVERY_PASSWORD, os.environ["PGPASSWORD"], "the-encryption-key"]
    arguments = (platform.shims / "arguments").read_text().replace("\0", " ")
    assert "backup now" in arguments
    stored = b"".join(path.read_bytes() for path in DESTINATION.rglob("*") if path.is_file())
    for secret in secrets:
        assert secret not in output
        assert secret not in arguments
        assert secret.encode() not in stored
    assert b"the orders" not in stored
    # What was copied but not encrypted is gone.
    assert not (WORK / "copy").exists()
