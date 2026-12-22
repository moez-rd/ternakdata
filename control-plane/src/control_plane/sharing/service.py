import uuid
from collections.abc import Iterable, Sequence

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.errors import ConflictError, ForbiddenError, InvalidRequestError, NotFoundError
from control_plane.ids import NamedRef, new_id, short_id
from control_plane.names import Names, commit_named
from control_plane.ports import QueryEngine, QueryResult
from control_plane.projects.models import Project
from control_plane.queries.service import (
    QueryNotAllowedError,
    check_project_query,
    run_project_query,
)
from control_plane.sharing.models import QueryEndpoint, Share, ShareConsumer
from control_plane.sharing.objects.query_endpoint import (
    EndpointCreate,
    EndpointParameter,
    EndpointUpdate,
    SharedEndpointRead,
    call_args,
    parameters_of,
    stored,
)
from control_plane.sharing.protocols.registry import PROTOCOLS
from control_plane.sharing.schemas import (
    ConsumerAdd,
    ConsumerRead,
    ShareCreate,
    SharedShareRead,
    ShareUpdate,
)
from control_plane.users.models import User
from control_plane.users.schemas import ServiceAccountRef
from control_plane.users.service import find_or_register


def _share_names(project_id: uuid.UUID) -> Names:
    return Names("share", Share, (Share.project_id == project_id,))


def _endpoint_names(share_id: uuid.UUID) -> Names:
    return Names("endpoint", QueryEndpoint, (QueryEndpoint.share_id == share_id,))


class SharingService:
    """A project's shares: what it gives to consumers, who they are, and calling the query
    endpoints shares hold.

    Owners define a project's shares and their endpoints and say who the consumers are, as
    that hands the data to people outside the project. Every member may see and call them.
    A consumer sees only the shares given to them, and only how to call their endpoints:
    not their queries, nor anything else of the project.
    """

    def __init__(
        self,
        session: AsyncSession,
        engine: QueryEngine,
        principal: Principal,
    ) -> None:
        self.session = session
        self.engine = engine
        self.principal = principal

    # --- Shares ---------------------------------------------------------------------------

    async def list_shares(self, project_id: str) -> Sequence[Share]:
        project = await self._project(project_id)
        found = await self.session.scalars(
            select(Share)
            .where(Share.project_id == project.id)
            .order_by(func.lower(Share.display_name))
        )
        return found.all()

    async def get_share(self, project_id: str, share_id: str) -> Share:
        return await self._share(await self._project(project_id), share_id)

    async def create_share(self, project_id: str, data: ShareCreate) -> Share:
        project = await self._project(project_id, owner=True)
        await _share_names(project.id).check_free(self.session, data.display_name)
        share = Share(
            id=await new_id(self.session, Share),
            project_id=project.id,
            display_name=data.display_name,
            description=data.description,
            protocols=list(data.protocols),
        )
        self.session.add(share)
        await commit_named(self.session)
        return share

    async def update_share(self, project_id: str, share_id: str, data: ShareUpdate) -> Share:
        share = await self._share(await self._project(project_id, owner=True), share_id)
        if data.display_name is not None:
            names = _share_names(share.project_id)
            await names.check_free(self.session, data.display_name, besides=share.id)
            share.display_name = data.display_name
        if data.description is not None:
            share.description = data.description
        if data.protocols is not None:
            share.protocols = list(data.protocols)
        share.updated_at = func.now()
        await commit_named(self.session)
        await self.session.refresh(share)
        return share

    async def delete_share(self, project_id: str, share_id: str) -> None:
        """Deletes the share and its endpoints: its consumers can no longer read them."""
        share = await self._share(await self._project(project_id, owner=True), share_id)
        await self.session.delete(share)
        await self.session.commit()

    # --- Consumers ------------------------------------------------------------------------

    async def list_consumers(self, project_id: str, share_id: str) -> Sequence[ConsumerRead]:
        share = await self._share(await self._project(project_id), share_id)
        rows = await self.session.execute(
            select(ShareConsumer, User, Project)
            .join(User, User.id == ShareConsumer.user_id)
            .outerjoin(Project, Project.id == User.project_id)
            .where(ShareConsumer.share_id == share.id)
            .order_by(ShareConsumer.created_at, ShareConsumer.user_id)
        )
        return [_consumer(consumer, user, home) for consumer, user, home in rows]

    async def add_consumer(self, project_id: str, share_id: str, data: ConsumerAdd) -> ConsumerRead:
        """Gives the share to a person, registered now if they are not yet, or to a service
        account."""
        share = await self._share(await self._project(project_id, owner=True), share_id)
        name = share.display_name
        home = None  # the project a service account belongs to
        if data.email is not None:
            user = await find_or_register(self.session, data.email)
            await self.session.flush()
        else:
            user, home = await self._service_account(data.service_account)
        if await self.session.get(ShareConsumer, (share.id, user.id)) is not None:
            raise ConflictError(f"Already a consumer of share '{name}'")
        consumer = ShareConsumer(share_id=share.id, user_id=user.id)
        self.session.add(consumer)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(f"Already a consumer of share '{name}'") from None
        await self.session.refresh(consumer)
        return _consumer(consumer, user, home)

    async def _service_account(self, account_id: str | None) -> tuple[User, Project]:
        found = await self.session.execute(
            select(User, Project)
            .join(Project, Project.id == User.project_id)
            .where(User.short_id == account_id)
        )
        row = found.one_or_none()
        if row is None:
            raise NotFoundError(f"Service account '{account_id}' not found")
        user, home = row
        return user, home

    async def remove_consumer(self, project_id: str, share_id: str, user_id: uuid.UUID) -> None:
        share = await self._share(await self._project(project_id, owner=True), share_id)
        consumer = await self.session.get(ShareConsumer, (share.id, user_id))
        if consumer is None:
            raise NotFoundError(f"User '{user_id}' is not a consumer of share '{share_id}'")
        await self.session.delete(consumer)
        await self.session.commit()

    # --- Query endpoints ------------------------------------------------------------------

    async def list_endpoints(self, project_id: str, share_id: str) -> Sequence[QueryEndpoint]:
        share = await self._share(await self._project(project_id), share_id)
        return await self._endpoints([share.id])

    async def get_endpoint(self, project_id: str, share_id: str, endpoint_id: str) -> QueryEndpoint:
        share = await self._share(await self._project(project_id), share_id)
        return await self._endpoint(share, endpoint_id)

    async def create_endpoint(
        self, project_id: str, share_id: str, data: EndpointCreate
    ) -> QueryEndpoint:
        project = await self._project(project_id, owner=True)
        share = await self._share(project, share_id)
        await self._check(project, data.sql, data.parameters)
        await _endpoint_names(share.id).check_free(self.session, data.display_name)
        endpoint = QueryEndpoint(
            id=await new_id(self.session, QueryEndpoint),
            share_id=share.id,
            display_name=data.display_name,
            description=data.description,
            sql=data.sql,
            parameters=stored(data.parameters),
            max_rows=data.max_rows,
        )
        self.session.add(endpoint)
        await commit_named(self.session)
        return endpoint

    async def update_endpoint(
        self, project_id: str, share_id: str, endpoint_id: str, data: EndpointUpdate
    ) -> QueryEndpoint:
        project = await self._project(project_id, owner=True)
        endpoint = await self._endpoint(await self._share(project, share_id), endpoint_id)
        if data.sql is not None or data.parameters is not None:
            sql = data.sql if data.sql is not None else endpoint.sql
            parameters = (
                data.parameters
                if data.parameters is not None
                else parameters_of(endpoint.parameters)
            )
            await self._check(project, sql, parameters)
            endpoint.sql = sql
            endpoint.parameters = stored(parameters)
        if data.display_name is not None:
            names = _endpoint_names(endpoint.share_id)
            await names.check_free(self.session, data.display_name, besides=endpoint.id)
            endpoint.display_name = data.display_name
        if data.description is not None:
            endpoint.description = data.description
        if data.max_rows is not None:
            endpoint.max_rows = data.max_rows
        endpoint.updated_at = func.now()
        await commit_named(self.session)
        await self.session.refresh(endpoint)
        return endpoint

    async def delete_endpoint(self, project_id: str, share_id: str, endpoint_id: str) -> None:
        project = await self._project(project_id, owner=True)
        endpoint = await self._endpoint(await self._share(project, share_id), endpoint_id)
        await self.session.delete(endpoint)
        await self.session.commit()

    # --- Reading shares -------------------------------------------------------------------

    async def shared(self) -> Sequence[SharedShareRead]:
        """The shares given to the caller, as a consumer, with their endpoints."""
        if self.principal.user_id is None:
            return []
        rows = (
            await self.session.execute(
                select(Share, Project)
                .join(Project, Project.id == Share.project_id)
                .join(ShareConsumer, ShareConsumer.share_id == Share.id)
                .where(ShareConsumer.user_id == self.principal.user_id)
                .order_by(func.lower(Project.display_name), func.lower(Share.display_name))
            )
        ).all()
        endpoints = await self._endpoints([share.id for share, _ in rows])
        return [
            SharedShareRead(
                project=NamedRef.model_validate(project),
                id=short_id(share.id),
                display_name=share.display_name,
                description=share.description,
                protocols=share.protocols,
                endpoints=[
                    SharedEndpointRead.model_validate(e)
                    for e in endpoints
                    if e.share_id == share.id
                ],
            )
            for share, project in rows
        ]

    async def call(
        self,
        project_id: str,
        share_id: str,
        endpoint_id: str,
        values: Sequence[tuple[str, str]],
        limit: int | None = None,
        *,
        protocol: str,
    ) -> QueryResult:
        """Runs the endpoint's query with the caller's values for its parameters, as text
        (a query string), and returns at most `limit` rows, and never more than the
        endpoint's max_rows. For the project's members and the share's consumers, over a
        protocol the share enables."""
        project, share = await self._readable(project_id, share_id)
        if protocol not in share.protocols:
            raise ForbiddenError(
                f"Share '{share.display_name}' is not read over {PROTOCOLS[protocol].title}"
            )
        endpoint = await self._endpoint(share, endpoint_id)
        try:
            args = call_args(parameters_of(endpoint.parameters), values)
        except ValueError as error:
            raise InvalidRequestError(str(error)) from None
        max_rows = min(limit or endpoint.max_rows, endpoint.max_rows)
        try:
            return await run_project_query(
                self.session, self.engine, project.id, endpoint.sql, max_rows, args
            )
        except QueryNotAllowedError as error:
            # A catalog it reads was deleted or is not active.
            raise ConflictError(f"The endpoint's query cannot run now: {error}") from None

    # --- Helpers --------------------------------------------------------------------------

    async def _project(self, project_id: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, project_id, owner=owner)

    async def _readable(self, project_id: str, share_id: str) -> tuple[Project, Share]:
        """The share, for a member of its project or one of its consumers."""
        try:
            project = await self._project(project_id)
        except NotFoundError:
            if self.principal.user_id is None:
                raise
            row = (
                await self.session.execute(
                    select(Project, Share)
                    .join(Share, Share.project_id == Project.id)
                    .join(ShareConsumer, ShareConsumer.share_id == Share.id)
                    .where(
                        Project.short_id == project_id,
                        Share.short_id == share_id,
                        ShareConsumer.user_id == self.principal.user_id,
                    )
                )
            ).first()
            # Not theirs: as for any project they are not in, it does not exist for them.
            if row is None:
                raise
            project, share = row
            return project, share
        return project, await self._share(project, share_id)

    async def _share(self, project: Project, share_id: str) -> Share:
        share = await self.session.scalar(
            select(Share).where(Share.project_id == project.id, Share.short_id == share_id)
        )
        if share is None:
            raise NotFoundError(f"Share '{share_id}' not found in project '{project.display_name}'")
        return share

    async def _endpoint(self, share: Share, endpoint_id: str) -> QueryEndpoint:
        endpoint = await self.session.scalar(
            select(QueryEndpoint).where(
                QueryEndpoint.share_id == share.id, QueryEndpoint.short_id == endpoint_id
            )
        )
        if endpoint is None:
            raise NotFoundError(
                f"Endpoint '{endpoint_id}' not found in share '{share.display_name}'"
            )
        return endpoint

    async def _endpoints(self, share_ids: Sequence[uuid.UUID]) -> Sequence[QueryEndpoint]:
        if not share_ids:
            return []
        found = await self.session.scalars(
            select(QueryEndpoint)
            .where(QueryEndpoint.share_id.in_(share_ids))
            .order_by(func.lower(QueryEndpoint.display_name))
        )
        return found.all()

    async def _check(
        self, project: Project, sql: str, parameters: Sequence[EndpointParameter]
    ) -> None:
        """Refuses a query that may not run here, or whose parameters are not those
        declared."""
        used = await check_project_query(self.session, project.id, sql)
        declared = {p.name for p in parameters}
        if undeclared := sorted(used - declared):
            raise InvalidRequestError(
                f"The query uses {_list(':' + n for n in undeclared)}: add "
                f"{'it' if len(undeclared) == 1 else 'them'} to the parameters"
            )
        if unused := sorted(declared - used):
            raise InvalidRequestError(
                f"The query does not use the parameter{'s' if len(unused) > 1 else ''} "
                f"{_list(unused)}"
            )


def _consumer(consumer: ShareConsumer, user: User, home: Project | None) -> ConsumerRead:
    return ConsumerRead(
        user_id=user.id,
        email=user.email,
        service_account=(
            None
            if user.name is None or home is None
            else ServiceAccountRef(
                id=user.short_id, name=user.name, project=NamedRef.model_validate(home)
            )
        ),
        display_name=user.display_name,
        pending=user.pending,
        added_at=consumer.created_at,
    )


def _list(names: Iterable[str]) -> str:
    return ", ".join(names)
