import logging
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.grants.applier import (
    NO_LOSS,
    AccessApplier,
    can_be_created,
    grant_name,
    objects_of,
)
from control_plane.grants.models import AccessChange, Grant
from control_plane.grants.schemas import (
    AccessChangeRead,
    AllPeopleReceiver,
    GrantGive,
    GrantObject,
    GroupReceiver,
    PersonReceiver,
    ServiceAccountReceiver,
)
from control_plane.groups.models import Group, GroupMember
from control_plane.ids import new_id
from control_plane.issuer.subjects import Access
from control_plane.members.models import ProjectMember
from control_plane.ports import CatalogServer, CatalogServerError
from control_plane.projects.models import Project
from control_plane.users.models import User
from control_plane.volumes.models import Volume

logger = logging.getLogger(__name__)


async def new_grant(
    session: AsyncSession,
    principal: Principal,
    catalog: Catalog,
    access: Access,
    receiver: User | Group | None = None,
    *,
    namespace: str | None = None,
    table: str | None = None,
    volume: Volume | None = None,
) -> Grant:
    """`access` on `catalog`, or a namespace, table or volume of it, for a person, service account
    or group of its project, or for all its people (None), given by the caller. Not committed."""
    grant = Grant(
        id=await new_id(session, Grant),
        project_id=catalog.project_id,
        all_people=receiver is None,
        user_id=receiver.id if isinstance(receiver, User) else None,
        group_id=receiver.id if isinstance(receiver, Group) else None,
        catalog_id=catalog.id,
        namespace=namespace,
        table_name=table,
        volume_id=volume.id if volume else None,
        # The control plane itself keeps to it: nothing is left to apply.
        applied=volume is not None,
        access=access,
        given_by_id=principal.user_id,
    )
    session.add(grant)
    return grant


def log_given(
    principal: Principal,
    catalog: Catalog,
    access: Access,
    receiver: User | Group | None = None,
    *,
    namespace: str | None = None,
    table: str | None = None,
    volume: Volume | None = None,
) -> None:
    logger.info(
        "%s gave %s %s on %s",
        principal.username,
        name_in_log(receiver),
        access,
        _object_name(catalog, namespace, table, volume),
    )


def _object_name(
    catalog: Catalog, namespace: str | None, table: str | None, volume: Volume | None
) -> str:
    if volume is not None:
        name = f"{catalog.sql_name}.{volume.namespace}.{volume.name}"
        return f"volume {name} (volume {volume.id})"
    kind = "catalog" if namespace is None else "namespace" if table is None else "table"
    name = ".".join(part for part in (catalog.sql_name, namespace, table) if part is not None)
    return f"{kind} {name} (catalog {catalog.id})"


def name_in_log(receiver: User | Group | None) -> str:
    if receiver is None:
        return "all people"
    if isinstance(receiver, Group):
        return f"group {receiver.display_name}"
    return receiver.email or f"service account {receiver.name}"


class GrantService:
    """The grants of a project. Only its owners, and platform admins, see and change them.

    A change works at once, also for tokens issued before; at most a query that already reads
    its tables finishes. While the catalog server is down it is kept, and applied later.
    """

    def __init__(
        self,
        session: AsyncSession,
        catalog_server: CatalogServer,
        applier: AccessApplier,
        principal: Principal,
    ) -> None:
        self.session = session
        self.catalog_server = catalog_server
        self.applier = applier
        self.principal = principal

    async def list(self, project_id: str) -> Sequence[Grant]:
        project = await find_project(self.session, self.principal, project_id, owner=True)
        return (
            await self.session.scalars(
                select(Grant)
                .join(Catalog, Catalog.id == Grant.catalog_id)
                .outerjoin(Volume, Volume.id == Grant.volume_id)
                .where(Grant.project_id == project.id)
                # Oldest first, by id: a change of access moves given_at, but not the grant.
                .order_by(
                    func.lower(Catalog.display_name),
                    func.coalesce(Grant.namespace, func.lower(Volume.namespace)).nulls_first(),
                    Volume.name.nulls_first(),
                    Grant.table_name.nulls_first(),
                    Grant.id,
                )
            )
        ).all()

    async def list_waiting(self, project_id: str) -> Sequence[AccessChangeRead]:
        """The project's changes of people, groups and grants that are not applied yet, oldest
        first."""
        project = await find_project(self.session, self.principal, project_id, owner=True)
        changes = (
            await self.session.scalars(
                select(AccessChange)
                .where(AccessChange.project_id == project.id)
                .order_by(AccessChange.id)
            )
        ).all()
        losing = {user_id for change in changes for user_id in change.losing}
        users = await self.session.scalars(select(User).where(User.id.in_(losing)))
        by_id = {user.id: user for user in users}
        in_groups = await self.session.execute(
            select(Group, GroupMember.user_id)
            .outerjoin(GroupMember, GroupMember.group_id == Group.id)
            .where(Group.id.in_({group_id for c in changes for group_id in c.groups_lose}))
            .order_by(func.lower(Group.display_name))
        )
        groups: dict[Group, set[UUID]] = {}
        for group, user_id in in_groups:
            groups.setdefault(group, set()).add(user_id)
        return [AccessChangeRead.of(change, by_id, groups) for change in changes]

    async def give(self, project_id: str, data: GrantGive) -> Grant:
        """Gives the receiver the access, in place of what it has on the object. The same
        access again only applies it again, to what has the name now."""
        project = await find_project(self.session, self.principal, project_id, owner=True)
        await self.applier.lock()
        catalog = await self._catalog(project, data.object)
        receiver = await self._receiver(project, data.receiver)
        volume = await self._volume(catalog, data.object)
        make_namespace = False
        if data.access is Access.WRITE and volume is None:
            try:
                await self._make_namespace(catalog, data.object)
            except CatalogServerError:
                make_namespace = True  # with the grant, once it is applied
        namespace = None
        if data.object.namespace and volume is None:
            namespace = grant_name(tuple(data.object.namespace))
        table = data.object.table
        grant = await self.session.scalar(
            select(Grant).where(
                Grant.catalog_id == catalog.id,
                Grant.namespace == namespace,
                Grant.table_name == table,
                Grant.volume_id == (volume.id if volume else None),
                Grant.user_id == (receiver.id if isinstance(receiver, User) else None),
                Grant.group_id == (receiver.id if isinstance(receiver, Group) else None),
            )
        )
        changed, loss = True, NO_LOSS
        if grant is None:
            grant = await new_grant(
                self.session,
                self.principal,
                catalog,
                data.access,
                receiver,
                namespace=namespace,
                table=table,
                volume=volume,
            )
            await self.session.flush()
            await self.session.refresh(grant)
        elif grant.access is data.access:
            changed = False
        else:
            # Read is all that is less than write.
            if data.access is Access.READ:
                loss = await self.applier.loss_of([grant])
            grant.access = data.access
            grant.given_by_id = self.principal.user_id
            grant.given_at = func.now()
        grant.applied = volume is not None
        await self.applier.commit_grants(
            objects_of([grant]),
            loss=loss,
            make_namespace=make_namespace,
        )
        if changed:
            log_given(
                self.principal,
                catalog,
                data.access,
                receiver,
                namespace=namespace,
                table=table,
                volume=volume,
            )
        await self.session.refresh(grant)
        return grant

    async def take(self, project_id: str, grant_id: str) -> None:
        """Takes the grant away."""
        project = await find_project(self.session, self.principal, project_id, owner=True)
        await self.applier.lock()
        grant = await self.session.scalar(
            select(Grant).where(Grant.project_id == project.id, Grant.short_id == grant_id)
        )
        if grant is None:
            raise NotFoundError(f"Grant '{grant_id}' not found")
        access, receiver = grant.access, name_in_log(grant.receiver)
        name = _object_name(grant.catalog, grant.namespace, grant.table_name, grant.volume)
        objects, loss = objects_of([grant]), await self.applier.loss_of([grant])
        await self.session.delete(grant)
        await self.applier.commit_grants(objects, loss=loss)
        logger.info("%s took %s on %s from %s", self.principal.username, access, name, receiver)

    async def _catalog(self, project: Project, on: GrantObject) -> Catalog:
        catalog = await self.session.scalar(
            select(Catalog).where(Catalog.project_id == project.id, Catalog.sql_name == on.catalog)
        )
        if catalog is None:
            raise NotFoundError(f"Catalog '{on.catalog}' not found in project '{project.short_id}'")
        if on.namespace is not None and catalog.status != CatalogStatus.ACTIVE:
            raise ConflictError(f"Catalog '{on.catalog}' is not active")
        return catalog

    async def _volume(self, catalog: Catalog, on: GrantObject) -> Volume | None:
        """The volume that the access is on, if it is on one. Volumes are in namespaces of one
        level."""
        if on.namespace is None or on.volume is None:
            return None
        namespace = ".".join(on.namespace)
        volume = await self.session.scalar(
            select(Volume).where(
                Volume.catalog_id == catalog.id,
                func.lower(Volume.namespace) == namespace,
                Volume.name == on.volume,
            )
        )
        if volume is None:
            raise NotFoundError(f"Volume '{on.catalog}.{namespace}.{on.volume}' not found")
        return volume

    async def _make_namespace(self, catalog: Catalog, on: GrantObject) -> None:
        """Creates the namespace that write is given on, if it is not there. Its parent must
        be."""
        if on.namespace is None or on.table is not None:
            return
        namespace = tuple(on.namespace)
        if await self.catalog_server.find_object(catalog.id, namespace) is not None:
            return
        if not can_be_created(grant_name(namespace)):
            raise InvalidRequestError(
                f"There is no namespace {'.'.join(namespace)}, and none can be created with that "
                "name: use at most 63 letters, digits and _, and no digit first"
            )
        await self.catalog_server.create_namespace(catalog.id, namespace)

    async def _receiver(
        self,
        project: Project,
        receiver: AllPeopleReceiver | PersonReceiver | ServiceAccountReceiver | GroupReceiver,
    ) -> User | Group | None:
        """The person, service account or group of the project; None for all people."""
        match receiver:
            case PersonReceiver(user_id=user_id):
                user = await self.session.scalar(
                    select(User)
                    .join(ProjectMember, ProjectMember.user_id == User.id)
                    .where(
                        ProjectMember.project_id == project.id,
                        User.id == user_id,
                        User.email.is_not(None),
                    )
                )
                if user is None:
                    raise NotFoundError(f"User '{user_id}' is not a person of the project")
                return user
            case ServiceAccountReceiver(id=account_id):
                account = await self.session.scalar(
                    select(User).where(User.project_id == project.id, User.short_id == account_id)
                )
                if account is None:
                    raise NotFoundError(f"Service account '{account_id}' not found")
                return account
            case GroupReceiver(id=group_id):
                group = await self.session.scalar(
                    select(Group).where(Group.project_id == project.id, Group.short_id == group_id)
                )
                if group is None:
                    raise NotFoundError(f"Group '{group_id}' not found")
                return group
            case _:
                return None
