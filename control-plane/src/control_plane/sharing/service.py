import uuid
from collections.abc import Iterable, Sequence
from dataclasses import replace

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.grants.losses import LossWaitsError
from control_plane.grants.missing import Need, RunsAs, missing_grants
from control_plane.grants.schemas import MissingGrantRead
from control_plane.ids import NamedRef, new_id, short_id
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.names import Names, commit_named
from control_plane.ports import QueryEngine, QueryResult, UnreadableError
from control_plane.projects.models import Project
from control_plane.queries.service import (
    QueryNotAllowedError,
    check_project_query,
    may_select_from,
    read_by,
    run_project_query,
)
from control_plane.service_accounts.run_as import account_disabled, find_run_as
from control_plane.sharing.models import (
    Collection,
    CollectionConsumer,
    CollectionEndpoint,
    QueryEndpoint,
)
from control_plane.sharing.objects.query_endpoint import (
    EndpointCreate,
    EndpointParameter,
    EndpointRead,
    EndpointUpdate,
    SharedEndpointRead,
    call_args,
    parameters_of,
    stored,
)
from control_plane.sharing.schemas import (
    CollectionCreate,
    CollectionUpdate,
    ConsumerAdd,
    ConsumerRead,
    SharedCollectionRead,
)
from control_plane.users.models import User
from control_plane.users.schemas import RunAsRead, ServiceAccountRef
from control_plane.users.service import find_or_register
from control_plane.volumes.models import Volume
from control_plane.volumes.paths import VolumePath


def _collection_names(project_id: uuid.UUID) -> Names:
    return Names("collection", Collection, (Collection.project_id == project_id,))


def _endpoint_names(project_id: uuid.UUID) -> Names:
    return Names("endpoint", QueryEndpoint, (QueryEndpoint.project_id == project_id,))


def _cannot_run(endpoint: QueryEndpoint, member: bool, reason: str) -> ConflictError:
    """The endpoint cannot be called now. A consumer (not `member`) is not told the reason."""
    if member:
        return ConflictError(reason)
    return ConflictError(f"{endpoint.label} is unavailable now: ask the owners of its project")


class SharingService:
    """A project's query endpoints, the collections that give them to consumers, and calling
    them.

    Owners define the endpoints and the collections and say who the consumers are, as that
    hands the data to people outside the project. Every member may see and call them all.
    A consumer sees only the collections given to them, and only how to call their
    endpoints: not their queries, nor anything else of the project.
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

    # --- Query endpoints ------------------------------------------------------------------

    async def list_endpoints(self, project_id: str) -> list[EndpointRead]:
        project = await self._project(project_id)
        found = await self.session.scalars(
            select(QueryEndpoint)
            .where(QueryEndpoint.project_id == project.id)
            .order_by(func.lower(QueryEndpoint.display_name))
        )
        return await self._reads(found.all())

    async def get_endpoint(self, project_id: str, endpoint_id: str) -> EndpointRead:
        return await self._read(await self._endpoint(await self._project(project_id), endpoint_id))

    async def create_endpoint(self, project_id: str, data: EndpointCreate) -> EndpointRead:
        project = await self._project(project_id, owner=True)
        await self._check(project, data.sql, data.parameters)
        await _endpoint_names(project.id).check_free(self.session, data.display_name)
        endpoint = QueryEndpoint(
            id=await new_id(self.session, QueryEndpoint),
            project_id=project.id,
            display_name=data.display_name,
            description=data.description,
            run_as=await find_run_as(self.session, project, data.run_as_id),
            sql=data.sql,
            parameters=stored(data.parameters),
            max_rows=data.max_rows,
        )
        self.session.add(endpoint)
        await commit_named(self.session)
        return await self._read(endpoint)

    async def update_endpoint(
        self, project_id: str, endpoint_id: str, data: EndpointUpdate
    ) -> EndpointRead:
        """Changes the endpoint, in every collection that holds it."""
        project = await self._project(project_id, owner=True)
        endpoint = await self._endpoint(project, endpoint_id)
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
            names = _endpoint_names(project.id)
            await names.check_free(self.session, data.display_name, besides=endpoint.id)
            endpoint.display_name = data.display_name
        if data.description is not None:
            endpoint.description = data.description
        if data.run_as_id is not None:
            endpoint.run_as = await find_run_as(self.session, project, data.run_as_id)
        if data.max_rows is not None:
            endpoint.max_rows = data.max_rows
        endpoint.updated_at = func.now()
        await commit_named(self.session)
        await self.session.refresh(endpoint)
        return await self._read(endpoint)

    async def delete_endpoint(self, project_id: str, endpoint_id: str) -> None:
        """Deletes the endpoint, which takes it out of its collections."""
        project = await self._project(project_id, owner=True)
        await self.session.delete(await self._endpoint(project, endpoint_id))
        await self.session.commit()

    # --- Collections ----------------------------------------------------------------------

    async def list_collections(self, project_id: str) -> Sequence[Collection]:
        project = await self._project(project_id)
        found = await self.session.scalars(
            select(Collection)
            .where(Collection.project_id == project.id)
            .order_by(func.lower(Collection.display_name))
        )
        return found.all()

    async def get_collection(self, project_id: str, collection_id: str) -> Collection:
        return await self._collection(await self._project(project_id), collection_id)

    async def create_collection(self, project_id: str, data: CollectionCreate) -> Collection:
        project = await self._project(project_id, owner=True)
        await _collection_names(project.id).check_free(self.session, data.display_name)
        collection = Collection(
            id=await new_id(self.session, Collection),
            project_id=project.id,
            display_name=data.display_name,
            description=data.description,
            protocols=list(data.protocols),
        )
        self.session.add(collection)
        await commit_named(self.session)
        return collection

    async def update_collection(
        self, project_id: str, collection_id: str, data: CollectionUpdate
    ) -> Collection:
        collection = await self._collection(
            await self._project(project_id, owner=True), collection_id
        )
        if data.display_name is not None:
            names = _collection_names(collection.project_id)
            await names.check_free(self.session, data.display_name, besides=collection.id)
            collection.display_name = data.display_name
        if data.description is not None:
            collection.description = data.description
        if data.protocols is not None:
            collection.protocols = list(data.protocols)
        collection.updated_at = func.now()
        await commit_named(self.session)
        await self.session.refresh(collection)
        return collection

    async def delete_collection(self, project_id: str, collection_id: str) -> None:
        """Deletes the collection. Its endpoints stay in the project."""
        collection = await self._collection(
            await self._project(project_id, owner=True), collection_id
        )
        await self.session.delete(collection)
        await self.session.commit()

    async def list_collection_endpoints(
        self, project_id: str, collection_id: str
    ) -> list[EndpointRead]:
        collection = await self._collection(await self._project(project_id), collection_id)
        found = await self.session.scalars(
            select(QueryEndpoint)
            .join(CollectionEndpoint, CollectionEndpoint.endpoint_id == QueryEndpoint.id)
            .where(CollectionEndpoint.collection_id == collection.id)
            .order_by(func.lower(QueryEndpoint.display_name))
        )
        return await self._reads(found.all())

    async def add_to_collection(
        self, project_id: str, collection_id: str, endpoint_id: str
    ) -> None:
        """Puts the endpoint in the collection, if it is not in it yet: its consumers may call
        it from now on."""
        project = await self._project(project_id, owner=True)
        collection = await self._collection(project, collection_id)
        endpoint = await self._endpoint(project, endpoint_id)
        try:
            await self.session.execute(
                insert(CollectionEndpoint)
                .values(project_id=project.id, collection_id=collection.id, endpoint_id=endpoint.id)
                .on_conflict_do_nothing()
            )
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise NotFoundError("The collection or the endpoint was deleted meanwhile") from None

    async def remove_from_collection(
        self, project_id: str, collection_id: str, endpoint_id: str
    ) -> None:
        project = await self._project(project_id, owner=True)
        collection = await self._collection(project, collection_id)
        endpoint = await self._endpoint(project, endpoint_id)
        held = await self.session.get(CollectionEndpoint, (collection.id, endpoint.id))
        if held is None:
            raise NotFoundError(
                f"Endpoint '{endpoint.display_name}' is not in collection "
                f"'{collection.display_name}'"
            )
        await self.session.delete(held)
        await self.session.commit()

    # --- Consumers ------------------------------------------------------------------------

    async def list_consumers(self, project_id: str, collection_id: str) -> Sequence[ConsumerRead]:
        collection = await self._collection(await self._project(project_id), collection_id)
        rows = await self.session.execute(
            select(CollectionConsumer, User, Project)
            .join(User, User.id == CollectionConsumer.user_id)
            .outerjoin(Project, Project.id == User.project_id)
            .where(CollectionConsumer.collection_id == collection.id)
            .order_by(CollectionConsumer.created_at, CollectionConsumer.user_id)
        )
        return [_consumer(consumer, user, home) for consumer, user, home in rows]

    async def add_consumer(
        self, project_id: str, collection_id: str, data: ConsumerAdd
    ) -> ConsumerRead:
        """Gives the collection to a person, registered now if they are not yet, or to a service
        account."""
        collection = await self._collection(
            await self._project(project_id, owner=True), collection_id
        )
        name = collection.display_name
        home = None  # the project a service account belongs to
        if data.email is not None:
            user = await find_or_register(self.session, data.email)
            await self.session.flush()
        else:
            user, home = await self._service_account(data.service_account)
        if await self.session.get(CollectionConsumer, (collection.id, user.id)) is not None:
            raise ConflictError(f"Already a consumer of collection '{name}'")
        consumer = CollectionConsumer(collection_id=collection.id, user_id=user.id)
        self.session.add(consumer)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(f"Already a consumer of collection '{name}'") from None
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

    async def remove_consumer(
        self, project_id: str, collection_id: str, user_id: uuid.UUID
    ) -> None:
        collection = await self._collection(
            await self._project(project_id, owner=True), collection_id
        )
        consumer = await self.session.get(CollectionConsumer, (collection.id, user_id))
        if consumer is None:
            raise NotFoundError(
                f"User '{user_id}' is not a consumer of collection '{collection_id}'"
            )
        await self.session.delete(consumer)
        await self.session.commit()

    # --- What consumers may read ----------------------------------------------------------

    async def shared(self) -> Sequence[SharedCollectionRead]:
        """The collections given to the caller, as a consumer, with their endpoints."""
        if self.principal.user_id is None:
            return []
        given = (
            await self.session.execute(
                select(Collection, Project)
                .join(Project, Project.id == Collection.project_id)
                .join(CollectionConsumer, CollectionConsumer.collection_id == Collection.id)
                .where(CollectionConsumer.user_id == self.principal.user_id)
                .order_by(func.lower(Project.display_name), func.lower(Collection.display_name))
            )
        ).all()
        held = (
            await self.session.execute(
                select(CollectionEndpoint.collection_id, QueryEndpoint)
                .join(QueryEndpoint, QueryEndpoint.id == CollectionEndpoint.endpoint_id)
                .where(CollectionEndpoint.collection_id.in_([c.id for c, _ in given]))
                .order_by(func.lower(QueryEndpoint.display_name))
            )
        ).all()
        return [
            SharedCollectionRead(
                project=NamedRef.model_validate(project),
                id=short_id(collection.id),
                display_name=collection.display_name,
                description=collection.description,
                protocols=collection.protocols,
                endpoints=[
                    SharedEndpointRead.model_validate(endpoint)
                    for collection_id, endpoint in held
                    if collection_id == collection.id
                ],
            )
            for collection, project in given
        ]

    async def call(
        self,
        project_id: str,
        endpoint_id: str,
        values: Sequence[tuple[str, str]],
        limit: int | None = None,
        *,
        protocol: str,
    ) -> QueryResult:
        """Runs the endpoint's query, as its run-as account, with the caller's values for its
        parameters, as text (a query string), and returns at most `limit` rows, and never more
        than the endpoint's max_rows. For the project's members, and the consumers of a
        collection that holds it and enables the protocol. Refused while the account is
        disabled or may not read what the query names. Only the project's members are told why:
        what the query reads, and as whom, is not for consumers."""
        endpoint, member = await self._callable(project_id, endpoint_id, protocol)
        if not endpoint.run_as.enabled:
            raise _cannot_run(endpoint, member, account_disabled(endpoint.label, endpoint.run_as))
        try:
            args = call_args(parameters_of(endpoint.parameters), values)
        except ValueError as error:
            raise InvalidRequestError(str(error)) from None
        max_rows = min(limit or endpoint.max_rows, endpoint.max_rows)
        account = ProjectSubject(
            endpoint.project_id, endpoint.run_as.id, Access.READ, is_service_account=True
        )
        try:
            return await run_project_query(
                self.session, self.engine, account, endpoint.sql, max_rows, args
            )
        except QueryNotAllowedError as error:
            # A catalog it reads was deleted or is not active.
            reason = f"The endpoint's query cannot run now: {error}"
            raise _cannot_run(endpoint, member, reason) from None
        except LossWaitsError:
            reason = str(LossWaitsError.of_account(endpoint.run_as.name or ""))
            raise _cannot_run(endpoint, member, reason) from None
        except UnreadableError as error:
            reason = (
                f"{endpoint.label} runs as service account '{endpoint.run_as.name}': "
                f"{error.what} not found, or the account has no read access. An owner of the "
                "project can give it on the Access page"
            )
            raise _cannot_run(endpoint, member, reason) from None

    # --- Helpers --------------------------------------------------------------------------

    async def _project(self, project_id: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, project_id, owner=owner)

    async def _callable(
        self, project_id: str, endpoint_id: str, protocol: str
    ) -> tuple[QueryEndpoint, bool]:
        """The endpoint, if the caller may call it over the protocol, and whether they are a
        member of its project (not only a consumer)."""
        try:
            project = await self._project(project_id)
        except NotFoundError:
            endpoint = await self._given(project_id, endpoint_id, protocol)
            # Not theirs to call: as for any project they are not in, it does not exist for
            # them.
            if endpoint is None:
                raise
            return endpoint, False
        return await self._endpoint(project, endpoint_id), True

    async def _given(
        self, project_id: str, endpoint_id: str, protocol: str
    ) -> QueryEndpoint | None:
        """The endpoint, if a collection given to the caller holds it and enables the
        protocol. One such collection is enough."""
        if self.principal.user_id is None:
            return None
        through = (
            select(CollectionEndpoint)
            .join(Collection, Collection.id == CollectionEndpoint.collection_id)
            .join(CollectionConsumer, CollectionConsumer.collection_id == Collection.id)
            .where(
                CollectionEndpoint.endpoint_id == QueryEndpoint.id,
                CollectionConsumer.user_id == self.principal.user_id,
                Collection.protocols.contains([protocol]),
            )
        )
        return await self.session.scalar(
            select(QueryEndpoint)
            .join(Project, Project.id == QueryEndpoint.project_id)
            .where(
                Project.short_id == project_id,
                QueryEndpoint.short_id == endpoint_id,
                through.exists(),
            )
        )

    async def _collection(self, project: Project, collection_id: str) -> Collection:
        collection = await self.session.scalar(
            select(Collection).where(
                Collection.project_id == project.id, Collection.short_id == collection_id
            )
        )
        if collection is None:
            raise NotFoundError(
                f"Collection '{collection_id}' not found in project '{project.display_name}'"
            )
        return collection

    async def _endpoint(self, project: Project, endpoint_id: str) -> QueryEndpoint:
        endpoint = await self.session.scalar(
            select(QueryEndpoint).where(
                QueryEndpoint.project_id == project.id, QueryEndpoint.short_id == endpoint_id
            )
        )
        if endpoint is None:
            raise NotFoundError(
                f"Endpoint '{endpoint_id}' not found in project '{project.display_name}'"
            )
        return endpoint

    async def _read(self, endpoint: QueryEndpoint) -> EndpointRead:
        [read] = await self._reads([endpoint])
        return read

    async def _reads(self, endpoints: Sequence[QueryEndpoint]) -> list[EndpointRead]:
        """The endpoints, all of one project, each with the collections that hold it and the
        grants its account lacks."""
        rows = (
            await self.session.execute(
                select(CollectionEndpoint.endpoint_id, Collection)
                .join(Collection, Collection.id == CollectionEndpoint.collection_id)
                .where(CollectionEndpoint.endpoint_id.in_([e.id for e in endpoints]))
                .order_by(func.lower(Collection.display_name))
            )
        ).all()
        missing = await self._missing_grants(endpoints)
        return [
            EndpointRead(
                id=short_id(endpoint.id),
                display_name=endpoint.display_name,
                description=endpoint.description,
                run_as=RunAsRead.model_validate(endpoint.run_as),
                sql=endpoint.sql,
                parameters=parameters_of(endpoint.parameters),
                max_rows=endpoint.max_rows,
                missing_grants=missing[endpoint.id],
                collections=[
                    NamedRef.model_validate(collection)
                    for endpoint_id, collection in rows
                    if endpoint_id == endpoint.id
                ],
                created_at=endpoint.created_at,
                updated_at=endpoint.updated_at,
            )
            for endpoint in endpoints
        ]

    async def _missing_grants(
        self, endpoints: Sequence[QueryEndpoint]
    ) -> dict[uuid.UUID, list[MissingGrantRead]]:
        """What the account of each lacks to read what its query names, by the endpoint's id.
        A catalog or volume that is gone is no missing grant."""
        if not endpoints:
            return {}
        project_id = endpoints[0].project_id
        reads = {endpoint.id: read_by(endpoint.sql) for endpoint in endpoints}
        found = await self.session.scalars(select(Catalog).where(Catalog.project_id == project_id))
        catalogs = {catalog.sql_name: catalog for catalog in found}
        volumes: dict[tuple[str, str, str], Volume] = {}
        if any(isinstance(read, VolumePath) for named in reads.values() for read in named):
            in_project = await self.session.scalars(
                select(Volume)
                .join(Catalog, Catalog.id == Volume.catalog_id)
                .where(Catalog.project_id == project_id)
            )
            volumes = {(v.catalog.sql_name, v.namespace.lower(), v.name): v for v in in_project}

        def needs(named: Iterable[tuple[str, ...] | VolumePath]) -> list[Need]:
            # By name, as the catalog server compares them: without case.
            found: dict[tuple[str, ...], Need] = {}
            for read in named:
                if isinstance(read, VolumePath):
                    key = (read.catalog.lower(), read.namespace.lower(), read.volume)
                    if volume := volumes.get(key):
                        found["volume", *key] = Need.of_volume(Access.READ, volume)
                    continue
                name, *namespace, table = read
                if catalog := catalogs.get(name.lower()):
                    need = Need(Access.READ, catalog, tuple(namespace), table=table)
                    if may_select_from(read):
                        read = read[:-1]
                        need = replace(
                            need,
                            namespace=read[1:-1],
                            table=read[-1],
                            or_table=(need.namespace, table),
                        )
                    key = ("table", *(part.lower() for part in read))
                    # The table named itself asks more than one that its name may mean.
                    if key not in found or need.or_table is None:
                        found[key] = need
            return list(found.values())

        return await missing_grants(
            self.session,
            project_id,
            {e.id: RunsAs(e.run_as, needs(reads[e.id])) for e in endpoints},
        )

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


def _consumer(consumer: CollectionConsumer, user: User, home: Project | None) -> ConsumerRead:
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
