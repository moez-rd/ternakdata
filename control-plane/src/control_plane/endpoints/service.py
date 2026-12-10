import uuid
from collections import Counter
from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.endpoints.models import Endpoint, EndpointConsumer
from control_plane.endpoints.schemas import (
    ConsumerAdd,
    ConsumerRead,
    EndpointCreate,
    EndpointParameter,
    EndpointUpdate,
    SharedEndpointRead,
    parse_value,
)
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.ports import QueryArg, QueryCatalog, QueryEngine, QueryResult
from control_plane.projects.models import Project
from control_plane.queries.statements import QueryNotAllowedError, check_query, query_parameters
from control_plane.users.models import User
from control_plane.users.service import find_or_register


class EndpointService:
    """Data endpoints: parameterized queries a project publishes for others to call.

    Owners define a project's endpoints and say who else may call one, its consumers, as
    that hands the endpoint's data to people outside the project. Every member may see and
    call the project's endpoints. A consumer sees only the endpoints shared with them, and
    only how to call them: not their query, nor anything else of the project.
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

    async def list(self, project_slug: str) -> Sequence[Endpoint]:
        project = await find_project(self.session, self.principal, project_slug)
        found = await self.session.scalars(
            select(Endpoint).where(Endpoint.project_id == project.id).order_by(Endpoint.slug)
        )
        return found.all()

    async def get(self, project_slug: str, slug: str) -> Endpoint:
        project = await find_project(self.session, self.principal, project_slug)
        return await self._find(project, slug)

    async def create(self, project_slug: str, data: EndpointCreate) -> Endpoint:
        project = await find_project(self.session, self.principal, project_slug, owner=True)
        await self._check(project, data.sql, data.parameters)
        endpoint = Endpoint(
            project_id=project.id,
            slug=data.slug,
            display_name=data.display_name,
            description=data.description,
            sql=data.sql,
            parameters=_stored(data.parameters),
            max_rows=data.max_rows,
        )
        self.session.add(endpoint)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(
                f"Endpoint '{data.slug}' already exists in project '{project_slug}'"
            ) from None
        return endpoint

    async def update(self, project_slug: str, slug: str, data: EndpointUpdate) -> Endpoint:
        project = await find_project(self.session, self.principal, project_slug, owner=True)
        endpoint = await self._find(project, slug)
        if data.sql is not None or data.parameters is not None:
            sql = data.sql if data.sql is not None else endpoint.sql
            parameters = data.parameters if data.parameters is not None else _parameters(endpoint)
            await self._check(project, sql, parameters)
            endpoint.sql = sql
            endpoint.parameters = _stored(parameters)
        if data.display_name is not None:
            endpoint.display_name = data.display_name
        if data.description is not None:
            endpoint.description = data.description
        if data.max_rows is not None:
            endpoint.max_rows = data.max_rows
        await self.session.commit()
        return endpoint

    async def delete(self, project_slug: str, slug: str) -> None:
        """Deletes the endpoint: its consumers can no longer call it."""
        project = await find_project(self.session, self.principal, project_slug, owner=True)
        await self.session.delete(await self._find(project, slug))
        await self.session.commit()

    async def list_consumers(self, project_slug: str, slug: str) -> Sequence[ConsumerRead]:
        project = await find_project(self.session, self.principal, project_slug)
        endpoint = await self._find(project, slug)
        rows = await self.session.execute(
            select(EndpointConsumer, User)
            .join(User, User.id == EndpointConsumer.user_id)
            .where(EndpointConsumer.endpoint_id == endpoint.id)
            .order_by(EndpointConsumer.created_at, EndpointConsumer.user_id)
        )
        return [_consumer(consumer, user) for consumer, user in rows]

    async def add_consumer(self, project_slug: str, slug: str, data: ConsumerAdd) -> ConsumerRead:
        """Lets someone call the endpoint; registers them if they are not yet."""
        project = await find_project(self.session, self.principal, project_slug, owner=True)
        endpoint = await self._find(project, slug)
        user = await find_or_register(self.session, data, self.issuer)
        await self.session.flush()
        if await self.session.get(EndpointConsumer, (endpoint.id, user.id)) is not None:
            raise ConflictError(f"Already a consumer of endpoint '{slug}'")
        consumer = EndpointConsumer(endpoint_id=endpoint.id, user_id=user.id)
        self.session.add(consumer)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(f"Already a consumer of endpoint '{slug}'") from None
        await self.session.refresh(consumer)
        return _consumer(consumer, user)

    async def remove_consumer(self, project_slug: str, slug: str, user_id: uuid.UUID) -> None:
        project = await find_project(self.session, self.principal, project_slug, owner=True)
        endpoint = await self._find(project, slug)
        consumer = await self.session.get(EndpointConsumer, (endpoint.id, user_id))
        if consumer is None:
            raise NotFoundError(f"User '{user_id}' is not a consumer of endpoint '{slug}'")
        await self.session.delete(consumer)
        await self.session.commit()

    async def shared(self) -> Sequence[SharedEndpointRead]:
        """The endpoints shared with the caller, as a consumer."""
        if self.principal.user_id is None:
            return []
        rows = await self.session.execute(
            select(Endpoint, Project.slug)
            .join(Project, Project.id == Endpoint.project_id)
            .join(EndpointConsumer, EndpointConsumer.endpoint_id == Endpoint.id)
            .where(EndpointConsumer.user_id == self.principal.user_id)
            .order_by(Project.slug, Endpoint.slug)
        )
        return [
            SharedEndpointRead(
                project=project,
                slug=endpoint.slug,
                display_name=endpoint.display_name,
                description=endpoint.description,
                parameters=_parameters(endpoint),
                max_rows=endpoint.max_rows,
            )
            for endpoint, project in rows
        ]

    async def call(
        self,
        project_slug: str,
        slug: str,
        values: Sequence[tuple[str, str]],
        limit: int | None = None,
    ) -> QueryResult:
        """Runs the endpoint's query with the caller's values for its parameters, as text
        (a query string), and returns at most `limit` rows, and never more than the
        endpoint's max_rows. For its project's members and its consumers."""
        project, endpoint = await self._callable(project_slug, slug)
        args = _args(endpoint, values)
        catalogs = await self._catalogs(project)
        try:
            check_query(endpoint.sql, [c.name for c in catalogs])
        except QueryNotAllowedError as error:
            # A catalog it reads was deleted or is not active.
            raise ConflictError(f"The endpoint's query cannot run now: {error}") from None
        max_rows = min(limit or endpoint.max_rows, endpoint.max_rows)
        return await self.engine.run(catalogs, endpoint.sql, max_rows, args)

    async def _callable(self, project_slug: str, slug: str) -> tuple[Project, Endpoint]:
        try:
            project = await find_project(self.session, self.principal, project_slug)
        except NotFoundError:
            if self.principal.user_id is None:
                raise
            row = (
                await self.session.execute(
                    select(Project, Endpoint)
                    .join(Endpoint, Endpoint.project_id == Project.id)
                    .join(EndpointConsumer, EndpointConsumer.endpoint_id == Endpoint.id)
                    .where(
                        Project.slug == project_slug,
                        Endpoint.slug == slug,
                        EndpointConsumer.user_id == self.principal.user_id,
                    )
                )
            ).first()
            # Not theirs: as for any project they are not in, it does not exist for them.
            if row is None:
                raise
            project, endpoint = row
            return project, endpoint
        return project, await self._find(project, slug)

    async def _find(self, project: Project, slug: str) -> Endpoint:
        endpoint = await self.session.scalar(
            select(Endpoint).where(Endpoint.project_id == project.id, Endpoint.slug == slug)
        )
        if endpoint is None:
            raise NotFoundError(f"Endpoint '{slug}' not found in project '{project.slug}'")
        return endpoint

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


def _args(endpoint: Endpoint, values: Sequence[tuple[str, str]]) -> dict[str, QueryArg]:
    parameters = {p.name: p for p in _parameters(endpoint)}
    if repeated := sorted(
        name for name, count in Counter(n for n, _ in values).items() if count > 1
    ):
        raise InvalidRequestError(f"Give each parameter once: {_list(repeated)}")
    given = dict(values)
    if unknown := sorted(set(given) - set(parameters)):
        takes = f"it takes {_list(parameters)}" if parameters else "it takes none"
        raise InvalidRequestError(f"The endpoint has no parameter {_list(unknown)}: {takes}")
    args: dict[str, QueryArg] = {}
    for name, parameter in parameters.items():
        text = given.get(name, parameter.default)
        if text is None:
            raise InvalidRequestError(f"Give a value for the parameter {name}")
        try:
            args[name] = parse_value(parameter.type, text)
        except ValueError as error:
            raise InvalidRequestError(f"The parameter {name}: {error}") from None
    return args


def _parameters(endpoint: Endpoint) -> list[EndpointParameter]:
    return [EndpointParameter.model_validate(p) for p in endpoint.parameters]


def _stored(parameters: Sequence[EndpointParameter]) -> list[dict[str, Any]]:
    return [p.model_dump(mode="json") for p in parameters]


def _consumer(consumer: EndpointConsumer, user: User) -> ConsumerRead:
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
