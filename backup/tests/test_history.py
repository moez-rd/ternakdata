"""What the control plane reads of backups, and that its requests are answered. No control plane
runs in these tests: the service needs only its tables, and makes backups without them too."""

import json
import os
import re
import signal
import threading
import time
from datetime import datetime

import pytest

from backup.history import History
from backup.settings import DESTINATION, WORK
from tests.conftest import (
    DATABASE,
    RECOVERY_PASSWORD,
    Platform,
    empty,
    postgres_on,
    sql,
    wait_until,
)
from tests.test_checks import a_pack, change

FIELDS = ("kind", "reads", "status", "cause", "error", "warning")


def brief(platform: Platform) -> list[tuple]:
    return [tuple(item[name] for name in FIELDS) for item in platform.history()]


def at(text: str) -> datetime:
    return datetime.fromisoformat(text)


def ended(platform: Platform, id: str) -> dict:
    """The item, once it came to an end."""

    def item() -> dict:
        return next(item for item in platform.history() if item["id"] == id)

    wait_until(lambda: item()["finished_at"] is not None)
    return item()


# --- What is noted ---


def test_backups_and_checks_of_the_command_are_noted(platform: Platform) -> None:
    platform.set_clock("2026-03-02T12:00")
    assert platform.run("check")[0] == 0
    platform.back_up()
    for command in (["check"], ["check", "--read-all"]):
        assert platform.run(*command)[0] == 0

    all_data, structure, backup, nothing = platform.history()
    assert brief(platform) == [
        ("check", "all", "succeeded", "command", None, None),
        ("check", "structure", "succeeded", "command", None, None),
        ("backup", None, "succeeded", "command", None, None),
        (
            "check",
            "structure",
            "failed",
            "command",
            f"No backups in {platform.destination} yet",
            None,
        ),
    ]
    # As the list shows it.
    assert f"{backup['size'] / 1024**2:.1f} MiB" == platform.listed()[0][-1]
    assert all_data["size"] is structure["size"] is nothing["size"] is None
    assert at(backup["started_at"]) == at(backup["finished_at"]) == at("2026-03-02T12:00Z")
    assert (backup["tries"], backup["removed"], backup["lease_expires_at"]) == (1, False, None)


def test_a_running_backup_is_noted_and_says_that_it_goes_on(platform: Platform) -> None:
    platform.changes["history.BEAT"] = "0.05"
    platform.shim("pg_basebackup", before=platform.pause("copying"))
    backup = platform.start("now")
    platform.wait_for("copying")

    (before,) = platform.history()
    assert (before["status"], before["finished_at"]) == ("running", None)
    wait_until(lambda: platform.history()[0]["lease_expires_at"] > before["lease_expires_at"])

    platform.resume("copying")
    backup.communicate(timeout=60)
    assert platform.history()[0]["status"] == "succeeded"


def test_what_runs_says_its_step(platform: Platform) -> None:
    """At once: long before its next sign of life."""
    for command, program, when, step in (
        (["now"], "pg_basebackup", "*", "Copying PostgreSQL"),
        (["now"], "restic", "*prune*", "Removing old backups"),
        (["check"], "restic", "*check*", "Checking the backups"),
        (["check", "--read-all"], "restic", "*check*", "Reading all data of the backups"),
    ):
        name = f"{program}{len(platform.history())}"
        platform.shim(program, when=when, before=platform.pause(name))
        running = platform.start(*command)
        platform.wait_for(name)
        wait_until(lambda step=step: platform.history()[0]["step"] == step, seconds=8)
        platform.resume(name)
        running.communicate(timeout=60)
        (platform.shims / program).unlink()
        assert platform.history()[0]["status"] == "succeeded"
        assert platform.history()[0]["step"] is None


def test_a_step_does_not_wait_for_postgresql(monkeypatch: pytest.MonkeyPatch) -> None:
    asked, answers = threading.Event(), threading.Event()
    written = []

    def query(statement: str) -> str:
        if "SET lease_expires_at" in statement:
            asked.set()
            assert answers.wait(20)
            written.append(re.findall(r'"step": "(.*?)"', statement)[0])
        return '{"id": "1", "others": []}'

    monkeypatch.setattr("backup.postgres.query", query)
    with History(str).record("backup", "command") as item:
        item.now("first")
        assert asked.wait(5)
        started = time.monotonic()
        item.now("second")
        item.now("third")
        assert time.monotonic() - started < 1
        answers.set()
        wait_until(lambda: len(written) == 2)
    assert written == ["first", "third"]


def test_what_the_schedule_makes_and_when_it_goes_on(platform: Platform) -> None:
    platform.env |= {"BACKUP_KEEP_DAILY": "1", "BACKUP_KEEP_WEEKLY": "0"}
    platform.set_clock("2026-03-02T12:00")
    with platform.service() as service:
        service.wait_for("The next backup is made at 2026-03-03 02:00")
        wait_until(lambda: platform.state().get("late_at") is not None)
        state = platform.state()
        for name, value in {
            "is_off": False,
            "settings_error": None,
            "destination": {"kind": "folder", "path": platform.destination},
            "schedule": "0 2 * * *",
            "timezone": "UTC",
            "keep_daily": 1,
            "keep_weekly": 0,
            "last_check": None,
            "damage": None,
        }.items():
            assert state[name] == value, name
        assert at(state["next_at"]) == at("2026-03-03T02:00Z")
        # Two days after backups were turned on.
        assert at(state["since"]) == at("2026-03-02T12:00Z")
        assert at(state["late_at"]) == at("2026-03-04T12:00Z")

        for day in (3, 4):
            platform.set_clock(f"2026-03-0{day}T02:00")
            service.wait_for(f"The next backup is made at 2026-03-0{day + 1} 02:00")
        wait_until(lambda: at(platform.state()["late_at"]) == at("2026-03-06T02:00Z"))
        state = platform.state()
        assert at(state["next_at"]) == at("2026-03-05T02:00Z")
        assert (state["last_check"]["part"], state["last_check"]["parts"]) == (2, 7)

    assert brief(platform) == 2 * [("backup", None, "succeeded", "schedule", None, None)]
    assert [item["removed"] for item in platform.history()] == [False, True]


def test_tries_of_the_schedule_that_fail_in_a_row_are_one_item(platform: Platform) -> None:
    platform.set_clock("2026-03-02T12:00")
    broken = platform.shims / "broken"
    broken.write_text("first")
    platform.shim("pg_basebackup", before=f"[ -e {broken} ] && cat {broken} >&2 && exit 1")
    with platform.service() as service:
        service.wait_for("The next backup")
        for hour in (2, 3, 4):
            broken.write_text(f"reason {hour}")
            platform.set_clock(f"2026-03-03T0{hour}:00")
            service.wait_for(f"It is tried again at 2026-03-03 0{hour + 1}:00")
        wait_until(lambda: at(platform.state()["next_at"]) == at("2026-03-03T05:00Z"))

        (failed,) = platform.history()
        assert (failed["status"], failed["cause"], failed["tries"]) == ("failed", "schedule", 3)
        assert failed["error"] == "PostgreSQL could not be copied. reason 4"
        assert at(failed["started_at"]) == at(failed["finished_at"]) == at("2026-03-03T02:00Z")
        assert at(failed["last_try_at"]) == at("2026-03-03T04:00Z")

        # One made by hand that fails is an item of its own.
        assert platform.run("now")[0] == 1
        broken.unlink()
        platform.set_clock("2026-03-03T05:00")
        service.wait_for("The next backup is made at 2026-03-04 02:00")
        # The next failure is another outage.
        broken.write_text("again")
        platform.set_clock("2026-03-04T02:00")
        service.wait_for("It is tried again at 2026-03-04 03:00")

    assert [(i["status"], i["cause"], i["tries"]) for i in platform.history()] == [
        ("failed", "schedule", 1),
        ("succeeded", "schedule", 1),
        ("failed", "command", 1),
        ("failed", "schedule", 3),
    ]


def test_no_secret_gets_into_the_history(platform: Platform) -> None:
    database = os.environ["PGPASSWORD"]
    said = f"{RECOVERY_PASSWORD} {database} https://key:se@cret@storage/a it's \\\\ :id \\$data"
    platform.shim("pg_basebackup", before=f'echo "{said}" >&2; exit 1')

    assert platform.run("now")[0] == 1

    (item,) = platform.history()
    assert item["error"] == (
        "PostgreSQL could not be copied. *** *** https://***@storage/a it's \\ :id $data"
    )


# --- Damage ---


def test_damage_is_told_until_a_check_of_all_data_finds_none(platform: Platform) -> None:
    platform.set_clock("2026-03-01T12:00")
    platform.back_up()
    pack = a_pack()
    was = change(pack)
    assert platform.run("check", "--read-all")[0] == 1
    (check, _) = platform.history()
    assert (check["status"], check["reads"]) == ("failed", "all")
    assert "The check found damage" in check["error"]
    assert pack.name in check["error"]

    platform.set_clock("2026-03-02T12:00")
    assert platform.run("now")[0] == 1
    backup = platform.history()[0]
    assert backup["status"] == "succeeded"
    assert backup["warning"].startswith("Old backups are kept, as a check found damage: ")
    assert pack.name in backup["warning"]

    with platform.service():
        wait_until(lambda: platform.state().get("damage") is not None)
        state = platform.state()
        assert pack.name in state["damage"]["found"]
        # When it was found first.
        assert at(state["damage"]["found_at"]) == at("2026-03-01T12:00Z")
        assert state["last_check"]["reads"] == "structure"

        pack.write_bytes(was)
        id = platform.ask("check", "all")
        assert ended(platform, id)["status"] == "succeeded"
        wait_until(lambda: platform.state()["damage"] is None)
        assert platform.state()["last_check"]["reads"] == "all"


def test_what_goes_wrong_after_a_backup_was_made_is_its_warning(platform: Platform) -> None:
    platform.shim("restic", when="*prune*", before="echo 'no connection' >&2; exit 1")

    assert platform.run("now")[0] == 0

    ((*_, status, _, error, warning),) = brief(platform)
    assert (status, error) == ("succeeded", None)
    assert warning == (
        "Old ones could not be removed. The next backup tries it again. no connection"
    )


# --- Requests ---


def test_a_request_is_taken_within_seconds(platform: Platform) -> None:
    """With the service's own pace."""
    with platform.service() as service:
        service.wait_for("The next backup is made at")
        for kind, reads in (("backup", None), ("check", "structure"), ("check", "all")):
            id = platform.ask(kind, reads)
            asked = time.monotonic()
            wait_until(lambda: platform.history()[0]["status"] != "queued")
            assert time.monotonic() - asked < 10
            item = ended(platform, id)
            assert (item["status"], item["cause"], item["reads"]) == ("succeeded", "person", reads)
    assert len(platform.listed()) == 1


def test_a_request_that_fails_says_why_and_is_not_tried_again(platform: Platform) -> None:
    platform.set_clock("2026-03-02T12:00")
    platform.shim("pg_basebackup", before="echo 'no connection' >&2; exit 1")
    with platform.service() as service:
        service.wait_for("The next backup is made at")
        check = ended(platform, platform.ask("check", "all"))
        backup = ended(platform, platform.ask("backup"))
        assert (backup["status"], backup["error"]) == (
            "failed",
            "PostgreSQL could not be copied. no connection",
        )
        assert (check["status"], check["error"]) == (
            "failed",
            f"No backups in {platform.destination} yet",
        )
        service.wait_for("The backup failed: PostgreSQL could not be copied. no connection")
        time.sleep(1)
    assert service.log().count("Backing up") == 1


def test_a_request_waits_for_what_runs_and_a_backup_that_starts_takes_it_along(
    platform: Platform,
) -> None:
    platform.set_clock("2026-03-02T12:00")
    platform.back_up()
    platform.shim("restic", when="*check*", before=platform.pause("checking"))
    check = platform.start("check")
    platform.wait_for("checking")
    with platform.service() as service:
        service.wait_for("The next backup is made at")
        id = platform.ask("backup")
        time.sleep(1)
        assert platform.history()[0]["status"] == "queued"
        platform.resume("checking")
        check.communicate(timeout=60)
        assert ended(platform, id)["status"] == "succeeded"

    # While no service runs.
    id = platform.ask("backup")
    platform.back_up()
    newest, *others = platform.history()
    assert (newest["id"], newest["status"], newest["cause"]) == (id, "succeeded", "person")
    assert len(others) == 3


@pytest.mark.parametrize(
    ("setting", "value", "said"),
    [
        ("BACKUP_FOLDER", "", "Backups are off"),
        ("BACKUP_SCHEDULE", "never", "Backups cannot be made: BACKUP_SCHEDULE in .env is wrong"),
    ],
)
def test_a_service_that_can_make_none_says_so_and_refuses_requests(
    platform: Platform, setting: str, value: str, said: str
) -> None:
    platform.env[setting] = value
    platform.changes["service.EVERY"] = "0.05"
    with platform.service() as service:
        service.wait_for(said)
        item = ended(platform, platform.ask("backup"))
        assert (item["status"], item["started_at"]) == ("failed", None)
        assert item["error"].startswith(said)
        state = platform.state()
        assert state["is_off"] == (setting == "BACKUP_FOLDER")
        assert (state["settings_error"] or "") in item["error"]
        assert (state["next_at"], state["schedule"]) == (None, None)
        before = state["seen_at"]
        wait_until(lambda: platform.state()["seen_at"] > before)
    assert list(DESTINATION.iterdir()) == []


# --- Programs that end too early ---


def test_what_was_killed_does_not_stay_running(platform: Platform) -> None:
    platform.set_clock("2026-03-02T12:00")
    platform.shim("pg_basebackup", before="kill -9 0")
    assert platform.run("now")[0] == -signal.SIGKILL
    # This one was made.
    platform.shim("restic", when="*check*", before="kill -9 0")
    (platform.shims / "pg_basebackup").unlink()
    assert platform.run("now")[0] == -signal.SIGKILL
    (platform.shims / "restic").unlink()
    assert [item["status"] for item in platform.history()] == ["running", "failed"]

    with platform.service():
        wait_until(lambda: platform.history()[0]["status"] != "running")

    made, killed = platform.history()
    assert killed["error"] == "It was killed before it was done, or the server went off."
    assert (made["status"], made["error"]) == ("succeeded", None)
    assert made["size"] > 0
    assert made["step"] is killed["step"] is None


def test_a_killed_one_ends_without_a_destination_too(platform: Platform) -> None:
    platform.shim("pg_basebackup", before="kill -9 0")
    platform.run("now")
    platform.env["BACKUP_FOLDER"] = ""
    with platform.service():
        wait_until(lambda: platform.history()[0]["status"] == "failed")


def test_a_stopped_one_says_so(platform: Platform) -> None:
    for program, when in (("pg_basebackup", "*"), ("restic", "*check*")):
        platform.shim(program, when=when, before=platform.pause(program))
        backup = platform.start("now")
        platform.wait_for(program)
        os.killpg(backup.pid, signal.SIGTERM)
        backup.communicate(timeout=20)
        (platform.shims / program).unlink()

    made, stopped = brief(platform)
    assert stopped[2:] == ("failed", "command", "It was stopped before it was done.", None)
    assert made[2] == "succeeded"
    assert made[-1] == "It was stopped before old backups were checked and removed."


# --- Without the history ---


def test_backups_go_on_without_the_tables(platform: Platform) -> None:
    """As before the control plane first ran, or in an older version of it."""
    platform.env["PGDATABASE"] = "ternakdata"
    platform.set_clock("2026-03-02T12:00")

    output = platform.back_up()
    assert output.count('relation "backup_history" does not exist') == 1
    assert output.splitlines()[0].startswith("The backup history is not up to date, but backups go")

    with platform.service() as service:
        service.wait_for("The next backup is made at 2026-03-03 02:00")
        platform.set_clock("2026-03-03T02:00")
        service.wait_for("The next backup is made at 2026-03-04 02:00")
        assert "written again" not in service.log()
    assert len(platform.listed()) == 2


def test_the_service_goes_on_with_the_history_once_the_tables_are_there(
    platform: Platform,
) -> None:
    """On a new server the service starts before the control plane makes them."""
    sql("ALTER TABLE backup_service RENAME TO away", DATABASE)
    with platform.service() as service:
        service.wait_for("The backup history is not up to date")
        sql("ALTER TABLE away RENAME TO backup_service", DATABASE)
        service.wait_for("The backup history can be written again.")
        assert ended(platform, platform.ask("backup"))["status"] == "succeeded"
        assert service.log().count("The backup history") == 2


def test_a_backup_that_postgresql_did_not_note_is_found_by_the_service(platform: Platform) -> None:
    platform.set_clock("2026-03-02T12:00")
    sql("ALTER TABLE backup_history RENAME TO away", DATABASE)
    platform.shim("pg_verifybackup", before=platform.pause("copied"))
    backup = platform.start("now")
    platform.wait_for("copied")
    sql("ALTER TABLE away RENAME TO backup_history", DATABASE)
    platform.resume("copied")
    assert "is complete" in backup.communicate(timeout=60)[0]

    ((*_, status, cause, error, _),) = brief(platform)
    assert (status, cause, error) == ("succeeded", None, None)


# --- The history and the destination ---


def test_at_its_start_the_service_brings_the_history_in_line(platform: Platform) -> None:
    for day in ("2026-03-02", "2026-03-03"):
        platform.back_up(day)
    newest, oldest = platform.history()
    # One that the history does not know, one that is gone, and one of another server.
    sql(f"DELETE FROM backup_history WHERE id = '{newest['id']}'", DATABASE)
    gone = "00000000-0000-7000-8000-000000000000"
    sql(
        "INSERT INTO backup_history (id, kind, status, cause, created_at, finished_at, size, "
        f"installation) VALUES ('{gone}', 'backup', 'succeeded', 'schedule', '2026-03-01Z', "
        "'2026-03-01Z', 1, 'this')",
        DATABASE,
    )
    this = (WORK / "installation").read_text()
    (WORK / "installation").write_text("another")
    platform.back_up("2026-03-04")
    (WORK / "installation").write_text(this)
    sql("DELETE FROM backup_history WHERE installation = 'another'", DATABASE)
    sql(f"UPDATE backup_history SET removed = false WHERE id = '{gone}'", DATABASE)

    with platform.service():
        wait_until(lambda: len(platform.history()) == 4 and platform.history()[-1]["removed"])

    other, found, known, removed = platform.history()
    assert (other["installation"], other["cause"]) == ("another", None)
    assert (found["id"], found["cause"], found["size"]) == (newest["id"], None, newest["size"])
    assert at(found["started_at"]) == at("2026-03-03T02:00Z")
    assert known == oldest
    assert removed["id"] == gone


def test_after_a_restore_the_history_is_right(platform: Platform) -> None:
    """The copy of PostgreSQL was made while the backup that holds it still ran."""
    platform.back_up("2026-03-02")
    platform.back_up("2026-03-03")
    with postgres_on(platform.restore() / "postgres") as restored:
        copy = platform.history(restored)
        assert [item["status"] for item in copy] == ["running", "succeeded"]
        # Made after the one that is restored.
        platform.back_up("2026-03-04")
        before = platform.history()

        sql("TRUNCATE backup_history", DATABASE)
        rows = json.dumps(copy).replace("'", "''")
        sql(
            "INSERT INTO backup_history SELECT * FROM "
            f"jsonb_populate_recordset(NULL::backup_history, '{rows}')",
            DATABASE,
        )
    empty(WORK)

    platform.set_clock("2026-03-04T12:00")
    with platform.service():
        wait_until(lambda: len(platform.history()) == 3)
        wait_until(lambda: platform.state().get("late_at") is not None)
        # None of this installation yet, so it counts from now.
        assert at(platform.state()["late_at"]) == at("2026-03-06T12:00Z")

    after = platform.history()
    for name in ("id", "status", "size", "error", "removed", "installation"):
        assert [item[name] for item in after] == [item[name] for item in before], name
    assert {item["installation"] for item in after} != {platform.state()["installation"]}


def test_a_destination_that_cannot_be_read_is_no_trouble(platform: Platform) -> None:
    platform.set_clock("2026-03-02T12:00")
    platform.back_up()
    platform.env["RESTIC_PASSWORD"] = "another-password"
    with platform.service() as service:
        service.wait_for("The backup history could not be compared with the destination")
        time.sleep(0.5)
        assert service.process.poll() is None
        assert service.log().count("could not be compared") == 1
    assert platform.history()[0]["removed"] is False


def test_backups_stay_late_while_the_settings_are_wrong(platform: Platform) -> None:
    def late_at() -> str | None:
        return platform.state().get("late_at")

    platform.set_clock("2026-03-02T12:00")
    platform.back_up()
    with platform.service():
        wait_until(lambda: late_at() is not None)
    was = late_at()

    platform.env["BACKUP_SCHEDULE"] = "never"
    with platform.service():
        wait_until(lambda: platform.state()["settings_error"] is not None)
        assert late_at() == was
        assert platform.state()["destination"]["path"] == platform.destination
        assert platform.state()["last_check"]["reads"] == "structure"
