"""The service itself, and its role in PostgreSQL."""

import os
import signal
import time

import pytest

from backup.settings import DESTINATION
from tests.conftest import DATABASE, Platform, psql

OFF = "Backups are off: neither BACKUP_FOLDER nor BACKUP_S3_ENDPOINT is set in .env."


def test_without_a_destination_the_service_stays_up_and_says_that_it_does_nothing(
    platform: Platform,
) -> None:
    platform.env["BACKUP_FOLDER"] = ""
    service = platform.start("serve")
    assert service.stdout is not None
    assert service.stdout.readline().startswith(OFF)
    time.sleep(1)
    assert service.poll() is None
    assert list(DESTINATION.iterdir()) == []

    service.send_signal(signal.SIGTERM)
    service.wait(timeout=5)


@pytest.mark.parametrize("command", ["now", "list"])
def test_without_a_destination_a_command_fails_and_says_why(
    platform: Platform, command: str
) -> None:
    platform.env["BACKUP_FOLDER"] = ""

    code, output = platform.run(command)

    assert code == 1
    assert output.startswith(f"Error: {OFF}")


def test_a_postgresql_that_refuses_is_named_before_anything_is_stored(platform: Platform) -> None:
    platform.env["PGPASSWORD"] = "wrong"

    code, output = platform.run("now")

    assert code == 1
    assert "PostgreSQL cannot be reached" in output
    assert "password authentication failed" in output
    assert list(DESTINATION.iterdir()) == []


@pytest.mark.parametrize("database", ["lakekeeper", "openfga"])
def test_the_role_reads_no_database_of_another_application(database: str) -> None:
    with pytest.raises(AssertionError, match="permission denied for database"):
        psql(
            "SELECT 1",
            f"host={os.environ['PGHOST']} user=backup dbname={database}",
            os.environ["PGPASSWORD"],
        )


def test_the_role_may_replicate_and_no_more() -> None:
    rights = psql(
        "SELECT rolreplication, rolsuper, rolcreaterole, rolcreatedb, rolbypassrls, "
        "(SELECT count(*) FROM pg_auth_members WHERE member = pg_roles.oid) "
        "FROM pg_roles WHERE rolname = 'backup'",
        f"host={os.environ['PGHOST']} user=backup dbname=postgres",
        os.environ["PGPASSWORD"],
    )
    assert rights == "t|f|f|f|f|0"


def test_in_the_control_planes_database_the_role_reaches_the_backup_history_only(
    platform: Platform,
) -> None:
    def ask(statement: str, database: str) -> str:
        return psql(
            statement,
            f"host={os.environ['PGHOST']} user=backup dbname={database}",
            os.environ["PGPASSWORD"],
        )

    # The stack's init script lets it in there.
    assert ask("SELECT 1", "ternakdata") == "1"
    assert ask("SELECT count(*) FROM backup_history", DATABASE) == "0"
    for statement in (
        "SELECT 1 FROM users",
        "INSERT INTO users VALUES (gen_random_uuid())",
        "TRUNCATE backup_history",
        "CREATE TABLE mine ()",
    ):
        with pytest.raises(AssertionError, match="permission denied"):
            ask(statement, DATABASE)
