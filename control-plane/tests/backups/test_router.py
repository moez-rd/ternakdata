"""How backups go, as platform admins see it, and their requests. The backup service, which
writes the rest, has its own tests (backup/tests/test_history.py)."""

import asyncio
import dataclasses
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from control_plane.auth.deps import get_principal
from control_plane.auth.principal import LOCAL_PRINCIPAL, Principal
from control_plane.backups.models import (
    BackupCause,
    BackupItem,
    BackupKind,
    BackupServiceState,
    BackupStatus,
    CheckReads,
)
from control_plane.backups.service import BackupService
from control_plane.errors import ConflictError
from control_plane.openapi import schema as openapi
from control_plane.restore import end_what_ran
from control_plane.users.models import User

pytestmark = pytest.mark.anyio

BACKUPS = "/api/v1/backups"
CHECKS = f"{BACKUPS}/checks"
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)
S3 = {"kind": "s3", "endpoint": "https://s3.example.com", "bucket": "safe", "folder": "platform"}


class Platform:
    """What the backup service wrote, around the time now."""

    def __init__(self, session: AsyncSession, now: datetime) -> None:
        self.session = session
        self.now = now

    async def service(self, **fields: Any) -> None:
        """The service looked just now. It has gone on for ten days."""
        await self.session.execute(delete(BackupServiceState))
        values = {
            "id": 1,
            "seen_at": self.now,
            "installation": "this",
            "is_off": False,
            "since": self.now - 10 * DAY,
            "destination": S3,
            "schedule": "0 2 * * *",
            "timezone": "Asia/Jakarta",
            "keep_daily": 7,
            "keep_weekly": 4,
            "next_at": self.now + HOUR,
            "late_at": self.now + DAY,
        }
        self.session.add(BackupServiceState(**values | fields))
        await self.session.flush()

    async def item(self, status: str, ago: timedelta = HOUR, **fields: Any) -> uuid.UUID:
        """A backup of the schedule, unless the fields say otherwise."""
        at = self.now - ago
        values: dict[str, Any] = {
            "kind": BackupKind.BACKUP,
            "status": BackupStatus(status),
            "cause": BackupCause.SCHEDULE,
            "created_at": at,
            "installation": "this",
        }
        if status != "queued":
            values["started_at"] = at
        if status == "running":
            values["lease_expires_at"] = self.now + timedelta(minutes=1)
        if status in ("succeeded", "failed"):
            values["finished_at"] = at
        if status == "failed":
            values["error"] = "No connection"
        item = BackupItem(**values | fields)
        self.session.add(item)
        await self.session.flush()
        return item.id


@pytest.fixture
async def platform(session: AsyncSession) -> Platform:
    # The same for all of a test, which is one transaction.
    return Platform(session, (await session.scalars(select(func.now()))).one())


@pytest.fixture
async def ada(session: AsyncSession, app: FastAPI) -> Principal:
    """A platform admin who is signed in."""
    user = User(email="ada@example.com", display_name="Ada", is_platform_admin=True)
    session.add(user)
    await session.flush()
    principal = dataclasses.replace(LOCAL_PRINCIPAL, user_id=user.id, email=user.email)
    app.dependency_overrides[get_principal] = lambda: principal
    return principal


async def read(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.get(BACKUPS)
    assert response.status_code == 200, response.text
    return response.json()


async def state(client: httpx.AsyncClient) -> tuple[str, str | None, str | None]:
    body = await read(client)
    return body["state"], body["problem"], body["reason"]


# --- Who ---


async def test_only_platform_admins_reach_backups(
    app: FastAPI, client: httpx.AsyncClient, platform: Platform
) -> None:
    await platform.service()
    person = dataclasses.replace(
        LOCAL_PRINCIPAL, user_id=uuid.uuid7(), email="max@example.com", is_platform_admin=False
    )
    # The owner of a project is one of them: that is no right on the platform.
    for principal in (person, dataclasses.replace(person, email=None)):
        app.dependency_overrides[get_principal] = lambda principal=principal: principal
        for response in (
            await client.get(BACKUPS),
            await client.post(BACKUPS),
            await client.post(CHECKS, json={"reads": "all"}),
        ):
            assert response.status_code == 403
            assert response.json()["detail"].startswith("Only platform admins can ")
    assert await platform.session.scalar(select(func.count(BackupItem.id))) == 0


def test_the_api_only_reads_and_asks() -> None:
    paths = {path: set(does) for path, does in openapi()["paths"].items() if "backup" in path}

    assert paths == {BACKUPS: {"get", "post"}, CHECKS: {"post"}}


# --- The state ---


async def test_before_the_service_first_ran(client: httpx.AsyncClient) -> None:
    body = await read(client)

    assert (body["state"], body["problem"]) == ("not_running", "not_running")
    assert body["items"] == []
    assert body["destination"] is body["service_seen_at"] is body["next_at"] is None


async def test_waiting_for_the_first_then_fine(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    await platform.service()
    assert await state(client) == ("waiting", None, None)

    # Of another server, or gone: neither is a backup of this one.
    await platform.item("succeeded", installation="another")
    await platform.item("succeeded", removed=True)
    await platform.item("failed", installation="another")
    assert await state(client) == ("waiting", None, None)

    await platform.item("succeeded")
    assert await state(client) == ("fine", None, None)


async def test_off(client: httpx.AsyncClient, platform: Platform) -> None:
    since = platform.now - 3 * DAY
    await platform.service(is_off=True, since=since, destination=None, late_at=None, next_at=None)
    await platform.item("failed")

    body = await read(client)

    assert (body["state"], body["problem"]) == ("off", None)
    assert datetime.fromisoformat(body["off_since"]) == since


async def test_failed_until_one_succeeds(client: httpx.AsyncClient, platform: Platform) -> None:
    await platform.service()
    await platform.item("succeeded", 3 * HOUR)
    await platform.item("failed", 2 * HOUR)
    # A check says nothing about whether backups are made.
    await platform.item("succeeded", HOUR, kind="check", reads="all")
    assert await state(client) == ("failed", "failed", "No connection")

    await platform.item("running", timedelta(0))
    assert await state(client) == ("running", "failed", "No connection")

    await platform.item("succeeded", timedelta(0))
    assert await state(client) == ("running", None, None)


async def test_wrong_settings_are_a_failure_with_their_reason(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    wrong = "BACKUP_SCHEDULE in .env is wrong: it needs five fields"
    await platform.service(settings_error=wrong, schedule=None, next_at=None)
    await platform.item("succeeded")

    assert await state(client) == ("failed", "failed", wrong)


async def test_late_from_that_moment_on(client: httpx.AsyncClient, platform: Platform) -> None:
    moment = timedelta(microseconds=1)
    await platform.item("succeeded", 2 * DAY)

    await platform.service(late_at=platform.now + moment)
    assert await state(client) == ("fine", None, None)
    await platform.service(late_at=platform.now)
    assert await state(client) == ("late", "late", None)

    # With the reason of the last one, also while a new one runs.
    await platform.item("failed")
    assert await state(client) == ("late", "late", "No connection")
    await platform.item("running", timedelta(0))
    assert await state(client) == ("running", "late", "No connection")

    # One succeeded, and the service has not reckoned again.
    await platform.item("succeeded", timedelta(0))
    assert (await state(client))[1] is None


async def test_late_without_any_backup(client: httpx.AsyncClient, platform: Platform) -> None:
    await platform.service(late_at=platform.now - HOUR)

    assert await state(client) == ("late", "late", None)


async def test_the_service_is_gone_when_it_was_not_seen_for_30_seconds(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    await platform.item("succeeded")
    await platform.service(seen_at=platform.now - timedelta(seconds=29))
    assert await state(client) == ("fine", None, None)

    seen = platform.now - timedelta(seconds=30)
    await platform.service(seen_at=seen)
    body = await read(client)

    assert (body["state"], body["problem"]) == ("not_running", "not_running")
    assert datetime.fromisoformat(body["service_seen_at"]) == seen
    # What is known stays, but nothing comes next.
    assert body["destination"] == S3
    assert body["next_at"] is None
    assert len(body["items"]) == 1


async def test_a_backup_of_a_program_that_is_gone_does_not_run(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    await platform.service()
    gone = platform.now - timedelta(minutes=5)
    await platform.item("running", HOUR, lease_expires_at=gone, size=1000)
    await platform.item("running", timedelta(minutes=30), lease_expires_at=gone)

    body = await read(client)

    assert (body["state"], body["problem"]) == ("failed", "failed")
    killed, made = body["items"]
    said = "It was killed before it was done, or the server went off."
    assert (killed["status"], killed["error"], killed["warning"]) == ("failed", said, None)
    assert (made["status"], made["error"], made["warning"]) == ("succeeded", None, said)
    assert datetime.fromisoformat(killed["finished_at"]) == gone
    # Nor is it in the way.
    assert (await client.post(BACKUPS)).status_code == 202


async def test_the_step_of_what_runs(client: httpx.AsyncClient, platform: Platform) -> None:
    await platform.service()
    gone = platform.now - timedelta(minutes=5)
    await platform.item("running", HOUR, step="Copying PostgreSQL", lease_expires_at=gone)
    await platform.item("running", timedelta(0), step="Copying the files (1 of 3)")

    steps = [item["step"] for item in (await read(client))["items"]]

    assert steps == ["Copying the files (1 of 3)", None]


async def test_what_else_is_told(
    client: httpx.AsyncClient, platform: Platform, ada: Principal
) -> None:
    found_at = "2026-12-01T02:00:00Z"
    await platform.service(
        damage={"found_at": found_at, "found": "pack 12ab is missing"},
        last_check={"finished_at": found_at, "reads": "part", "part": 3, "parts": 30},
    )
    await platform.item("succeeded", cause="person", asked_by_id=ada.user_id, size=5000)

    body = await read(client)

    assert body["destination"] == S3
    assert (body["schedule"], body["timezone"]) == ("0 2 * * *", "Asia/Jakarta")
    assert (body["keep_daily"], body["keep_weekly"]) == (7, 4)
    assert body["damage"] == {"found_at": found_at, "found": "pack 12ab is missing"}
    assert body["last_check"] == {
        "finished_at": found_at,
        "reads": "part",
        "part": 3,
        "parts": 30,
    }
    (item,) = body["items"]
    assert item["asked_by"] == {"display_name": "Ada", "email": "ada@example.com"}
    assert (item["cause"], item["size"], item["removed"]) == ("person", 5000, False)

    await platform.service(destination={"kind": "folder", "path": "/mnt/disk"})
    assert (await read(client))["destination"] == {"kind": "folder", "path": "/mnt/disk"}


async def test_the_latest_100_the_newest_first(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    ids = [str(await platform.item("succeeded", n * HOUR)) for n in range(101)]

    assert [item["id"] for item in (await read(client))["items"]] == ids[:100]


def test_no_field_is_for_a_key_or_a_password() -> None:
    """The control plane is never told one, so no response can have one."""
    names = {
        column.name for table in (BackupItem, BackupServiceState) for column in table.__table__.c
    }
    schemas = openapi()["components"]["schemas"]
    for schema in ("BackupsRead", "BackupItemRead", "S3Destination", "FolderDestination"):
        names |= set(schemas[schema]["properties"])

    assert not [name for name in names if any(w in name for w in ("key", "password", "secret"))]


# --- Requests ---


async def test_a_backup_and_a_check_are_asked_for(
    client: httpx.AsyncClient, platform: Platform, ada: Principal
) -> None:
    await platform.service()
    for path, body, kind, reads in (
        (BACKUPS, None, "backup", None),
        (CHECKS, {}, "check", "structure"),
        (CHECKS, {"reads": "all"}, "check", "all"),
    ):
        response = await client.post(path, json=body)

        assert response.status_code == 202, response.text
        item = response.json()
        assert (item["kind"], item["reads"], item["status"]) == (kind, reads, "queued")
        assert (item["cause"], item["asked_by"]["email"]) == ("person", ada.email)
        assert item["started_at"] is None
        listed = await read(client)
        assert listed["items"][0] == item
        # Nothing runs yet.
        assert listed["state"] == "waiting"
        await platform.session.execute(delete(BackupItem))


async def test_a_check_reads_one_of_two(client: httpx.AsyncClient, platform: Platform) -> None:
    await platform.service()

    for body in ({"reads": "part"}, {"reads": "all", "folder": "/"}):
        assert (await client.post(CHECKS, json=body)).status_code == 422


@pytest.mark.parametrize(
    ("status", "kind", "said"),
    [
        ("queued", "backup", "A backup waits to start. Try again when it is done."),
        ("running", "backup", "A backup is running. Try again when it is done."),
        ("queued", "check", "A check waits to start. Try again when it is done."),
        ("running", "check", "A check is running. Try again when it is done."),
    ],
)
async def test_a_request_while_one_waits_or_runs_is_refused(
    client: httpx.AsyncClient, platform: Platform, status: str, kind: str, said: str
) -> None:
    await platform.service()
    await platform.item(status, kind=kind, reads="all" if kind == "check" else None)

    for response in (await client.post(BACKUPS), await client.post(CHECKS, json={})):
        assert response.status_code == 409
        assert response.json()["detail"] == said


@pytest.mark.parametrize(
    ("service", "said"),
    [
        (None, "The backup service is not running"),
        ({"seen_at": datetime(2026, 1, 1, tzinfo=UTC)}, "The backup service is not running"),
        ({"is_off": True}, "Backups are off"),
        ({"settings_error": "It is wrong."}, "Backups cannot be made: It is wrong."),
    ],
)
async def test_a_request_that_nothing_would_take_is_refused(
    client: httpx.AsyncClient, platform: Platform, service: dict[str, Any] | None, said: str
) -> None:
    if service is not None:
        await platform.service(**service)

    for response in (await client.post(BACKUPS), await client.post(CHECKS, json={})):
        assert response.status_code == 409
        assert response.json()["detail"].startswith(said)
    assert (await read(client))["items"] == []


async def test_of_two_requests_at_once_one_is_refused(test_database: str) -> None:
    """On connections of their own, as two requests have."""
    engine = create_async_engine(test_database, poolclass=NullPool)

    async def ask(kind: BackupKind) -> str:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            service = BackupService(session, LOCAL_PRINCIPAL)
            try:
                if kind == BackupKind.BACKUP:
                    await service.back_up()
                else:
                    await service.check(CheckReads.ALL)
            except ConflictError as error:
                return str(error)
            return "taken"

    try:
        async with AsyncSession(engine) as session:
            await Platform(session, datetime.now(UTC)).service()
            await session.commit()
        answers = await asyncio.gather(*(ask(kind) for kind in [*BackupKind] * 3))
        async with AsyncSession(engine) as session:
            assert await session.scalar(select(func.count(BackupItem.id))) == 1
    finally:
        async with AsyncSession(engine) as session:
            await session.execute(delete(BackupItem))
            await session.execute(delete(BackupServiceState))
            await session.commit()
        await engine.dispose()

    assert answers.count("taken") == 1
    assert sum("waits to start" in answer for answer in answers) == 5


# --- After a restore ---


async def test_what_waited_does_not_start_on_a_restored_server(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    await platform.service()
    assert (await client.post(BACKUPS)).status_code == 202

    await end_what_ran(platform.session, revoke_tokens=False)
    platform.session.expunge_all()

    (item,) = (await read(client))["items"]
    assert (item["status"], item["started_at"]) == ("failed", None)
    assert "restored" in item["error"]
    assert item["finished_at"]
    assert json.dumps(item).count("queued") == 0
