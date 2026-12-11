import uuid
from collections.abc import Iterable, Sequence

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.errors import ConflictError, ForbiddenError, InvalidRequestError, NotFoundError
from control_plane.ports import QueryCatalog, QueryEngine, QueryResult
from control_plane.projects.models import Project
from control_plane.queries.statements import QueryNotAllowedError, check_query, query_parameters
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
from control_plane.users.service import find_or_register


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
        issuer: str | None,
    ) -> None:
        self.session = session
        self.engine = engine
        self.principal = principal
        self.issuer = issuer

    # --- Shares ---------------------------------------------------------------------------

    async def list_shares(self, project_slug: str) -> Sequence[Share]:
        project = await self._project(project_slug)
        found = await self.session.scalars(
            select(Share).where(Share.project_id == project.id).order_by(Share.slug)
        )
        return found.all()

    async def get_share(self, project_slug: str, slug: str) -> Share:
        return await self._share(await self._project(project_slug), slug)

    async def create_share(self, project_slug: str, data: ShareCreate) -> Share:
        project = await self._project(project_slug, owner=True)
        share = Share(
            project_id=project.id,
            slug=data.slug,
            display_name=data.display_name,
            description=data.description,
            protocols=list(data.protocols),
        )
        self.session.add(share)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(
                f"Share '{data.slug}' already exists in project '{project_slug}'"
            ) from None
        return share

    async def update_share(self, project_slug: str, slug: str, data: ShareUpdate) -> Share:
        share = await self._share(await self._project(project_slug, owner=True), slug)
        if data.display_name is not None:
            share.display_name = data.display_name
        if data.description is not None:
            share.description = data.description
        if data.protocols is not None:
            share.protocols = list(data.protocols)
        share.updated_at = func.now()
        await self.session.commit()
        await self.session.refresh(share)
        return share

    async def delete_share(self, project_slug: str, slug: str) -> None:
        """Deletes the share and its endpoints: its consumers can no longer read them."""
        share = await self._share(await self._project(project_slug, owner=True), slug)
        await self.session.delete(share)
        await self.session.commit()

    # --- Consumers ------------------------------------------------------------------------

    async def list_consumers(self, project_slug: str, slug: str) -> Sequence[ConsumerRead]:
        share = await self._share(await self._project(project_slug), slug)
        rows = await self.session.execute(
            select(ShareConsumer, User)
            .join(User, User.id == ShareConsumer.user_id)
            .where(ShareConsumer.share_id == share.id)
            .order_by(ShareConsumer.created_at, ShareConsumer.user_id)
        )
        return [_consumer(consumer, user) for consumer, user in rows]

    async def add_consumer(self, project_slug: str, slug: str, data: ConsumerAdd) -> ConsumerRead:
        """Gives the share to someone; registers them if they are not yet."""
        share = await self._share(await self._project(project_slug, owner=True), slug)
        user = await find_or_register(self.session, data, self.issuer)
        await self.session.flush()
        if await self.session.get(ShareConsumer, (share.id, user.id)) is not None:
            raise ConflictError(f"Already a consumer of share '{slug}'")
        consumer = ShareConsumer(share_id=share.id, user_id=user.id)
        self.session.add(consumer)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(f"Already a consumer of share '{slug}'") from None
        await self.session.refresh(consumer)
        return _consumer(consumer, user)

    async def remove_consumer(self, project_slug: str, slug: str, user_id: uuid.UUID) -> None:
        share = await self._share(await self._project(project_slug, owner=True), slug)
        consumer = await self.session.get(ShareConsumer, (share.id, user_id))
        if consumer is None:
            raise NotFoundError(f"User '{user_id}' is not a consumer of share '{slug}'")
        await self.session.delete(consumer)
        await self.session.commit()

    # --- Query endpoints ------------------------------------------------------------------

    async def list_endpoints(self, project_slug: str, share_slug: str) -> Sequence[QueryEndpoint]:
        share = await self._share(await self._project(project_slug), share_slug)
        return await self._endpoints([share.id])

    async def get_endpoint(self, project_slug: str, share_slug: str, slug: str) -> QueryEndpoint:
        share = await self._share(await self._project(project_slug), share_slug)
        return await self._endpoint(share, slug)

    async def create_endpoint(
        self, project_slug: str, share_slug: str, data: EndpointCreate
    ) -> QueryEndpoint:
        project = await self._project(project_slug, owner=True)
        share = await self._share(project, share_slug)
        await self._check(project, data.sql, data.parameters)
        endpoint = QueryEndpoint(
            share_id=share.id,
            slug=data.slug,
            display_name=data.display_name,
            description=data.description,
            sql=data.sql,
            parameters=stored(data.parameters),
            max_rows=data.max_rows,
        )
        self.session.add(endpoint)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(
                f"Endpoint '{data.slug}' already exists in share '{share_slug}'"
            ) from None
        return endpoint

    async def update_endpoint(
        self, project_slug: str, share_slug: str, slug: str, data: EndpointUpdate
    ) -> QueryEndpoint:
        project = await self._project(project_slug, owner=True)
        endpoint = await self._endpoint(await self._share(project, share_slug), slug)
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
            endpoint.display_name = data.display_name
        if data.description is not None:
            endpoint.description = data.description
        if data.max_rows is not None:
            endpoint.max_rows = data.max_rows
        endpoint.updated_at = func.now()
        await self.session.commit()
        await self.session.refresh(endpoint)
        return endpoint

    async def delete_endpoint(self, project_slug: str, share_slug: str, slug: str) -> None:
        project = await self._project(project_slug, owner=True)
        endpoint = await self._endpoint(await self._share(project, share_slug), slug)
        await self.session.delete(endpoint)
        await self.session.commit()

    # --- Reading shares -------------------------------------------------------------------

    async def shared(self) -> Sequence[SharedShareRead]:
        """The shares given to the caller, as a consumer, with their endpoints."""
        if self.principal.user_id is None:
            return []
        rows = (
            await self.session.execute(
                select(Share, Project.slug)
                .join(Project, Project.id == Share.project_id)
                .join(ShareConsumer, ShareConsumer.share_id == Share.id)
                .where(ShareConsumer.user_id == self.principal.user_id)
                .order_by(Project.slug, Share.slug)
            )
        ).all()
        endpoints = await self._endpoints([share.id for share, _ in rows])
        return [
            SharedShareRead(
                project=project,
                slug=share.slug,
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
        project_slug: str,
        share_slug: str,
        slug: str,
        values: Sequence[tuple[str, str]],
        limit: int | None = None,
        *,
        protocol: str,
    ) -> QueryResult:
        """Runs the endpoint's query with the caller's values for its parameters, as text
        (a query string), and returns at most `limit` rows, and never more than the
        endpoint's max_rows. For the project's members and the share's consumers, over a
        protocol the share enables."""
        project, share = await self._readable(project_slug, share_slug)
        if protocol not in share.protocols:
            raise ForbiddenError(
                f"Share '{share.slug}' is not read over {PROTOCOLS[protocol].title}"
            )
        endpoint = await self._endpoint(share, slug)
        try:
            args = call_args(parameters_of(endpoint.parameters), values)
        except ValueError as error:
            raise InvalidRequestError(str(error)) from None
        catalogs = await self._catalogs(project)
        try:
            check_query(endpoint.sql, [c.name for c in catalogs])
        except QueryNotAllowedError as error:
            # A catalog it reads was deleted or is not active.
            raise ConflictError(f"The endpoint's query cannot run now: {error}") from None
        max_rows = min(limit or endpoint.max_rows, endpoint.max_rows)
        return await self.engine.run(catalogs, endpoint.sql, max_rows, args)

    # --- Helpers --------------------------------------------------------------------------

    async def _project(self, slug: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, slug, owner=owner)

    async def _readable(self, project_slug: str, share_slug: str) -> tuple[Project, Share]:
        """The share, for a member of its project or one of its consumers."""
        try:
            project = await self._project(project_slug)
        except NotFoundError:
            if self.principal.user_id is None:
                raise
            row = (
                await self.session.execute(
                    select(Project, Share)
                    .join(Share, Share.project_id == Project.id)
                    .join(ShareConsumer, ShareConsumer.share_id == Share.id)
                    .where(
                        Project.slug == project_slug,
                        Share.slug == share_slug,
                        ShareConsumer.user_id == self.principal.user_id,
                    )
                )
            ).first()
            # Not theirs: as for any project they are not in, it does not exist for them.
            if row is None:
                raise
            project, share = row
            return project, share
        return project, await self._share(project, share_slug)

    async def _share(self, project: Project, slug: str) -> Share:
        share = await self.session.scalar(
            select(Share).where(Share.project_id == project.id, Share.slug == slug)
        )
        if share is None:
            raise NotFoundError(f"Share '{slug}' not found in project '{project.slug}'")
        return share

    async def _endpoint(self, share: Share, slug: str) -> QueryEndpoint:
        endpoint = await self.session.scalar(
            select(QueryEndpoint).where(
                QueryEndpoint.share_id == share.id, QueryEndpoint.slug == slug
            )
        )
        if endpoint is None:
            raise NotFoundError(f"Endpoint '{slug}' not found in share '{share.slug}'")
        return endpoint

    async def _endpoints(self, share_ids: Sequence[uuid.UUID]) -> Sequence[QueryEndpoint]:
        if not share_ids:
            return []
        found = await self.session.scalars(
            select(QueryEndpoint)
            .where(QueryEndpoint.share_id.in_(share_ids))
            .order_by(QueryEndpoint.slug)
        )
        return found.all()

    async def _catalogs(self, project: Project) -> Sequence[QueryCatalog]:
        catalogs = await self.session.scalars(
            select(Catalog)
            .where(Catalog.project_id == project.id, Catalog.status == CatalogStatus.ACTIVE)
            .order_by(Catalog.slug)
        )
        return [QueryCatalog(c.slug, c.project_id, c.id) for c in catalogs]

    async def _check(
        self, project: Project, sql: str, parameters: Sequence[EndpointParameter]
    ) -> None:
        """Refuses a query that may not run here, or whose parameters are not those
        declared."""
        check_query(sql, [c.name for c in await self._catalogs(project)])
        used = query_parameters(sql)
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


def _consumer(consumer: ShareConsumer, user: User) -> ConsumerRead:
    return ConsumerRead(
        user_id=user.id,
        email=user.email,
        name=user.name,
        subject=user.subject,
        display_name=user.display_name,
        pending=user.pending,
        added_at=consumer.created_at,
    )


def _list(names: Iterable[str]) -> str:
    return ", ".join(names)
