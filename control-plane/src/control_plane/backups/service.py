import uuid
from datetime import datetime

from sqlalchemy import ColumnElement, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import require_platform_admin
from control_plane.auth.principal import Principal
from control_plane.backups.models import (
    SEEN_WITHIN,
    BackupCause,
    BackupItem,
    BackupKind,
    BackupServiceState,
    BackupStatus,
    CheckReads,
)
from control_plane.backups.schemas import (
    BackupItemRead,
    BackupProblem,
    BackupsRead,
    BackupState,
    Damage,
    LastCheck,
)
from control_plane.errors import ConflictError
from control_plane.users.schemas import PersonRef

ITEMS = 100
# What the backup service writes too, when it finds one that was killed (backup/history.py).
KILLED = "It was killed before it was done, or the server went off."


class BackupService:
    """Tells platform admins how backups go, and passes their requests on to the backup service.

    It cannot delete a backup, nor change the schedule, the destination or how many are kept:
    who takes over an admin's account must not reach the backups."""

    def __init__(self, session: AsyncSession, principal: Principal) -> None:
        self.session = session
        self.principal = principal

    async def read(self) -> BackupsRead:
        require_platform_admin(self.principal, "see backups")
        now = await self._now()
        service = await self._service()
        installation = service.installation if service else None
        found = await self.session.scalars(
            select(BackupItem)
            .order_by(BackupItem.created_at.desc(), BackupItem.id.desc())
            .limit(ITEMS)
        )
        problem, reason = await self._problem(service, now)
        off = service is not None and service.is_off
        if await self._runs(now):
            state = BackupState.RUNNING
        elif problem:
            state = BackupState(problem)
        elif off:
            state = BackupState.OFF
        elif await self._last_good(service) is None:
            state = BackupState.WAITING
        else:
            state = BackupState.FINE
        return BackupsRead.model_validate(
            {
                "state": state,
                "problem": problem,
                "reason": reason,
                "off_since": service.since if service and off else None,
                "destination": service and service.destination,
                "schedule": service and service.schedule,
                "timezone": service and service.timezone,
                "keep_daily": service and service.keep_daily,
                "keep_weekly": service and service.keep_weekly,
                "next_at": service.next_at
                if service and problem != BackupProblem.NOT_RUNNING
                else None,
                "last_check": service and service.last_check and LastCheck(**service.last_check),
                "damage": service and service.damage and Damage(**service.damage),
                "service_seen_at": service and service.seen_at,
                "items": [_item_read(item, installation, now) for item in found],
            }
        )

    async def back_up(self) -> BackupItemRead:
        require_platform_admin(self.principal, "start a backup")
        return await self._ask_for(BackupKind.BACKUP)

    async def check(self, reads: CheckReads) -> BackupItemRead:
        require_platform_admin(self.principal, "check backups")
        return await self._ask_for(BackupKind.CHECK, reads)

    async def _ask_for(self, kind: BackupKind, reads: CheckReads | None = None) -> BackupItemRead:
        """Adds a request. The backup service takes it when it looks next, in seconds."""
        # Until the commit nobody else changes the history: of two requests at once, the second
        # sees the first.
        await self.session.execute(
            text(f"LOCK TABLE {BackupItem.__tablename__} IN SHARE ROW EXCLUSIVE MODE")
        )
        now = await self._now()
        service = await self._service()
        if service is None or not _is_seen(service, now):
            raise ConflictError(
                "The backup service is not running, so nothing would start. On the server, "
                "docker compose up -d starts it."
            )
        if service.is_off:
            raise ConflictError(
                "Backups are off. To turn them on, set a backup destination in .env on the server."
            )
        if service.settings_error:
            raise ConflictError(f"Backups cannot be made: {service.settings_error}")
        active = await self.session.scalar(
            select(BackupItem)
            .where(or_(BackupItem.status == BackupStatus.QUEUED, _held(now)))
            .limit(1)
        )
        if active is not None:
            does = "waits to start" if active.status == BackupStatus.QUEUED else "is running"
            raise ConflictError(f"A {active.kind} {does}. Try again when it is done.")
        item = BackupItem(
            id=uuid.uuid7(),
            kind=kind,
            reads=reads,
            cause=BackupCause.PERSON,
            asked_by_id=self.principal.user_id,
        )
        self.session.add(item)
        await self.session.commit()
        await self.session.refresh(item, ["asked_by"])
        return _item_read(item, service.installation, now)

    async def _problem(
        self, service: BackupServiceState | None, now: datetime
    ) -> tuple[BackupProblem | None, str | None]:
        """What is wrong, the worst first, and why."""
        if service is None or not _is_seen(service, now):
            return BackupProblem.NOT_RUNNING, None
        if service.is_off:
            return None, None
        last = await self._last(service, now)
        reason = service.settings_error or (last.error if last else None)
        if service.late_at is not None and now >= service.late_at:
            good = await self._last_good(service)
            # The service reckons again a moment after a backup succeeded.
            if good is None or good < service.late_at:
                return BackupProblem.LATE, reason
        if reason:
            return BackupProblem.FAILED, reason
        return None, None

    async def _last(self, service: BackupServiceState, now: datetime) -> BackupItemRead | None:
        """The last backup of this installation that came to an end."""
        item = await self.session.scalar(
            select(BackupItem)
            .where(
                BackupItem.kind == BackupKind.BACKUP,
                BackupItem.installation == service.installation,
                BackupItem.status != BackupStatus.QUEUED,
                ~_held(now),
            )
            .order_by(BackupItem.created_at.desc(), BackupItem.id.desc())
            .limit(1)
        )
        return _item_read(item, service.installation, now) if item else None

    async def _last_good(self, service: BackupServiceState | None) -> datetime | None:
        """When the last backup of this installation succeeded that is still there."""
        if service is None:
            return None
        return await self.session.scalar(
            select(func.max(BackupItem.finished_at)).where(
                BackupItem.kind == BackupKind.BACKUP,
                BackupItem.installation == service.installation,
                BackupItem.status == BackupStatus.SUCCEEDED,
                ~BackupItem.removed,
            )
        )

    async def _runs(self, now: datetime) -> bool:
        return (
            await self.session.scalar(select(BackupItem.id).where(_held(now)).limit(1)) is not None
        )

    async def _service(self) -> BackupServiceState | None:
        return await self.session.scalar(select(BackupServiceState))

    async def _now(self) -> datetime:
        """PostgreSQL's clock, by which the backup service says when it was seen."""
        return (await self.session.scalars(select(func.now()))).one()


def _is_seen(service: BackupServiceState, now: datetime) -> bool:
    return service.seen_at > now - SEEN_WITHIN


def _held(now: datetime) -> ColumnElement[bool]:
    """Of the items: runs, by a program that is still there."""
    return (BackupItem.status == BackupStatus.RUNNING) & (
        func.coalesce(BackupItem.lease_expires_at, now) > now
    )


def _item_read(item: BackupItem, installation: str | None, now: datetime) -> BackupItemRead:
    status, error, warning = item.status, item.error, item.warning
    finished_at = item.finished_at
    if status == BackupStatus.RUNNING and (item.lease_expires_at or now) <= now:
        # The backup service writes the same once it runs again.
        finished_at = item.lease_expires_at
        if item.size is None:
            status, error = BackupStatus.FAILED, KILLED
        else:
            status, warning = BackupStatus.SUCCEEDED, KILLED
    return BackupItemRead(
        id=item.id,
        kind=item.kind,
        reads=item.reads,
        status=status,
        cause=item.cause,
        asked_by=PersonRef.model_validate(item.asked_by) if item.asked_by else None,
        created_at=item.created_at,
        started_at=item.started_at,
        finished_at=finished_at,
        size=item.size,
        step=item.step if status == BackupStatus.RUNNING else None,
        error=error,
        warning=warning,
        tries=item.tries,
        last_try_at=item.last_try_at,
        removed=item.removed,
        other_installation=item.installation not in (None, installation),
    )
