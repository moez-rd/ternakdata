"""Who gets no new token for the catalog server: whoever loses access by a change that it does
not have yet (AccessChange). A token issued now would still reach what was taken away."""

from typing import Self

import anyio
from sqlalchemy import and_, any_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.errors import UpstreamError
from control_plane.grants.models import AccessChange
from control_plane.groups.models import GroupMember
from control_plane.issuer.subjects import ProjectSubject
from control_plane.members.models import ProjectMember

# How long to wait for a change that is being applied right now, in seconds.
WAIT = 10.0
INTERVAL = 0.1


class LossWaitsError(UpstreamError):
    """Someone loses access by a change that the catalog server does not have yet."""

    def __init__(self, access: str = "Your access") -> None:
        super().__init__(
            f"{access} was reduced, and the catalog server does not have that yet. Try again in "
            "a moment"
        )

    @classmethod
    def of_account(cls, name: str) -> Self:
        return cls(f"The access of service account '{name}'")


async def loss_waits(session: AsyncSession, subject: ProjectSubject) -> bool:
    """Whether `subject` loses access by a change that is not applied: do not issue it a token.
    Waits for one whose first try goes on, which normally takes a moment."""
    if subject.user_id is None:
        return False  # the local user: nothing is taken from it
    in_group = exists().where(
        GroupMember.project_id == subject.project_id,
        GroupMember.user_id == subject.user_id,
        GroupMember.group_id == any_(AccessChange.groups_lose),
    )
    losing = or_(AccessChange.losing.contains([subject.user_id]), in_group)
    if not subject.is_service_account:
        # Not a platform admin outside the project.
        member = exists().where(
            ProjectMember.project_id == subject.project_id,
            ProjectMember.user_id == subject.user_id,
        )
        losing = or_(losing, and_(AccessChange.all_people_lose, member))
    waiting = select(AccessChange.failed).where(
        or_(AccessChange.project_id == subject.project_id, AccessChange.project_id.is_(None)),
        losing,
    )
    for _ in range(round(WAIT / INTERVAL)):
        changes = (await session.scalars(waiting)).all()
        if not changes:
            return False
        if any(changes):
            break
        await anyio.sleep(INTERVAL)
    return True
