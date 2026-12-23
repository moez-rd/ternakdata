import logging
import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.errors import NameTakenError, NotFoundError
from control_plane.grants.applier import AccessApplier, loss_by_leaving, objects_of
from control_plane.grants.models import Grant
from control_plane.grants.service import name_in_log
from control_plane.groups.models import Group, GroupMember
from control_plane.groups.schemas import GroupCreate, GroupRead, GroupUpdate
from control_plane.ids import new_id
from control_plane.members.models import ProjectMember
from control_plane.members.schemas import MemberRead
from control_plane.members.service import member_read
from control_plane.names import Names, commit_named
from control_plane.projects.models import Project
from control_plane.users.models import User

logger = logging.getLogger(__name__)

# The built-in group, as the console calls it. Another one of that name would be taken for it.
ALL_PEOPLE = "all people"


class GroupService:
    """The groups that a project's owners made. Only they, and platform admins, see and change
    them.

    A change of members works at once, also for tokens issued before. While the catalog server
    is down it is kept, and applied later (grants/applier.py).
    """

    def __init__(self, session: AsyncSession, applier: AccessApplier, principal: Principal) -> None:
        self.session = session
        self.applier = applier
        self.principal = principal

    async def list(self, project_id: str) -> Sequence[GroupRead]:
        project = await find_project(self.session, self.principal, project_id, owner=True)
        groups = await self.session.scalars(
            select(Group)
            .where(Group.project_id == project.id)
            .order_by(func.lower(Group.display_name))
        )
        return await self._read(project, groups.all())

    async def create(self, project_id: str, data: GroupCreate) -> GroupRead:
        project = await find_project(self.session, self.principal, project_id, owner=True)
        await self._check_free(project, data.display_name)
        group = Group(
            id=await new_id(self.session, Group),
            project_id=project.id,
            display_name=data.display_name,
        )
        self.session.add(group)
        await commit_named(self.session)
        logger.info("%s made %s", self.principal.username, _name(group))
        return (await self._read(project, [group]))[0]

    async def rename(self, project_id: str, group_id: str, data: GroupUpdate) -> GroupRead:
        """The catalog server knows it by its id, so nothing changes there."""
        project, group = await self._get(project_id, group_id)
        await self._check_free(project, data.display_name, besides=group.id)
        before = _name(group)
        group.display_name = data.display_name
        await commit_named(self.session)
        logger.info("%s renamed %s to %s", self.principal.username, before, group.display_name)
        return (await self._read(project, [group]))[0]

    async def delete(self, project_id: str, group_id: str) -> None:
        """Its grants and memberships go with it (CASCADE)."""
        _, group = await self._get(project_id, group_id, lock=True)
        grants = await self._grants(group)
        loss = loss_by_leaving(group, await self.applier.group_members(group.id), grants)
        name, objects = _name(group), objects_of(grants)
        await self.session.delete(group)
        await self.applier.commit_group(group.project_id, group.id, objects=objects, loss=loss)
        logger.info("%s deleted %s with %d grant(s)", self.principal.username, name, len(grants))

    async def add_member(self, project_id: str, group_id: str, user_id: uuid.UUID) -> None:
        """Again changes nothing."""
        _, group = await self._get(project_id, group_id, lock=True)
        user = await self.session.scalar(
            select(User)
            .join(ProjectMember, ProjectMember.user_id == User.id)
            .where(ProjectMember.project_id == group.project_id, User.id == user_id)
        )
        if user is None:
            raise NotFoundError(f"User '{user_id}' is not a member of project '{project_id}'")
        if await self.session.get(GroupMember, (group.id, user_id)) is not None:
            await self.session.commit()
            return
        self.session.add(
            GroupMember(group_id=group.id, user_id=user_id, project_id=group.project_id)
        )
        await self.applier.commit_group(group.project_id, group.id)
        logger.info("%s added %s to %s", self.principal.username, name_in_log(user), _name(group))

    async def remove_member(self, project_id: str, group_id: str, user_id: uuid.UUID) -> None:
        """Again changes nothing."""
        _, group = await self._get(project_id, group_id, lock=True)
        member = await self.session.get(GroupMember, (group.id, user_id))
        if member is None:
            await self.session.commit()
            return
        user = await self.session.get_one(User, user_id)
        loss = loss_by_leaving(group, [user], await self._grants(group))
        await self.session.delete(member)
        await self.applier.commit_group(group.project_id, group.id, loss=loss)
        logger.info(
            "%s took %s out of %s", self.principal.username, name_in_log(user), _name(group)
        )

    async def _get(
        self, project_id: str, group_id: str, *, lock: bool = False
    ) -> tuple[Project, Group]:
        """`lock`: for a change of who has access."""
        project = await find_project(self.session, self.principal, project_id, owner=True)
        if lock:
            await self.applier.lock()
        group = await self.session.scalar(
            select(Group).where(Group.project_id == project.id, Group.short_id == group_id)
        )
        if group is None:
            raise NotFoundError(f"Group '{group_id}' not found in project '{project_id}'")
        return project, group

    async def _grants(self, group: Group) -> Sequence[Grant]:
        return (await self.session.scalars(select(Grant).where(Grant.group_id == group.id))).all()

    async def _check_free(
        self, project: Project, name: str, *, besides: uuid.UUID | None = None
    ) -> None:
        if name.lower() == ALL_PEOPLE:
            raise NameTakenError("The built-in group is named 'All people': choose another name")
        names = Names("group", Group, (Group.project_id == project.id,))
        await names.check_free(self.session, name, besides=besides)

    async def _read(self, project: Project, groups: Sequence[Group]) -> Sequence[GroupRead]:
        ids = [group.id for group in groups]
        rows = await self.session.execute(
            select(GroupMember.group_id, ProjectMember, User)
            .join(
                ProjectMember,
                (ProjectMember.project_id == GroupMember.project_id)
                & (ProjectMember.user_id == GroupMember.user_id),
            )
            .join(User, User.id == GroupMember.user_id)
            .where(GroupMember.group_id.in_(ids))
            .order_by(ProjectMember.created_at, ProjectMember.user_id)
        )
        members: dict[uuid.UUID, list[MemberRead]] = {id_: [] for id_ in ids}
        for group_id, member, user in rows:
            members[group_id].append(member_read(project, member, user))
        counts = await self.session.execute(
            select(Grant.group_id, func.count())
            .where(Grant.group_id.in_(ids))
            .group_by(Grant.group_id)
        )
        grants = {group_id: count for group_id, count in counts}
        return [
            GroupRead(
                id=group.short_id,
                display_name=group.display_name,
                members=members[group.id],
                grants=grants.get(group.id, 0),
                created_at=group.created_at,
            )
            for group in groups
        ]


def _name(group: Group) -> str:
    return f"{name_in_log(group)} (group {group.id})"
