import uuid
from collections.abc import Sequence
from typing import assert_never

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.connections.models import Connection, ConnectionKind
from control_plane.connections.schemas import (
    ConnectionCreate,
    ConnectionUpdate,
    PostgresConnectionCreate,
    PostgresSettings,
    RestApiConnectionCreate,
    RestApiSettings,
    SampleRequest,
)
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.ports import (
    Login,
    PostgresLogin,
    RestApiLogin,
    Sample,
    SourceApi,
    SourceDatabase,
    SourceTable,
)
from control_plane.projects.models import Project
from control_plane.sealing import SecretBox


class ConnectionService:
    """A project's connections to sources of data, as the caller (`principal`) may use them.

    Members see which connections there are; owners manage them, and only owners make the
    control plane connect with one (test, list tables, try a resource), since that uses
    its secret.
    """

    def __init__(
        self,
        session: AsyncSession,
        sources: SourceDatabase,
        apis: SourceApi,
        secret_box: SecretBox,
        principal: Principal,
    ) -> None:
        self.session = session
        self.sources = sources
        self.apis = apis
        self.secret_box = secret_box
        self.principal = principal

    async def list(self, project_slug: str) -> Sequence[Connection]:
        project = await self._project(project_slug)
        result = await self.session.scalars(
            select(Connection).where(Connection.project_id == project.id).order_by(Connection.slug)
        )
        return result.all()

    async def get(self, project_slug: str, slug: str, *, owner: bool = False) -> Connection:
        project = await self._project(project_slug, owner=owner)
        connection = await self.session.scalar(
            select(Connection).where(Connection.project_id == project.id, Connection.slug == slug)
        )
        if connection is None:
            raise NotFoundError(f"Connection '{slug}' not found in project '{project_slug}'")
        return connection

    async def create(self, project_slug: str, data: ConnectionCreate) -> Connection:
        project = await self._project(project_slug, owner=True)
        connection_id = uuid.uuid7()
        match data:
            case PostgresConnectionCreate():
                secret = data.secret.get_secret_value()
            case RestApiConnectionCreate():
                secret = data.secret.get_secret_value() if data.secret is not None else ""
                _check_secret(data.settings, secret or None)
            case _:
                assert_never(data)
        secrets = {"secret": secret}
        connection = Connection(
            id=connection_id,
            project_id=project.id,
            slug=data.slug,
            display_name=data.display_name,
            kind=data.kind,
            settings=data.settings.model_dump(),
            sealed_secrets=self.secret_box.seal(secrets, connection_id.bytes),
        )
        self.session.add(connection)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(
                f"Slug '{data.slug}' is already taken in project '{project_slug}'"
            ) from None
        return connection

    async def update(self, project_slug: str, slug: str, data: ConnectionUpdate) -> Connection:
        connection = await self.get(project_slug, slug, owner=True)
        if data.display_name is not None:
            connection.display_name = data.display_name
        match connection.kind:
            case ConnectionKind.POSTGRES:
                self._update_postgres(connection, data)
            case ConnectionKind.REST_API:
                self._update_rest_api(connection, data)
            case _:
                assert_never(connection.kind)
        await self.session.commit()
        return connection

    def _update_postgres(self, connection: Connection, data: ConnectionUpdate) -> None:
        if data.settings is not None:
            if not isinstance(data.settings, PostgresSettings):
                raise InvalidRequestError("These are not the settings of a PostgreSQL connection")
            connection.settings = data.settings.model_dump()
        if data.secret is not None:
            secrets = {"secret": data.secret.get_secret_value()}
            connection.sealed_secrets = self.secret_box.seal(secrets, connection.id.bytes)

    def _update_rest_api(self, connection: Connection, data: ConnectionUpdate) -> None:
        old = RestApiSettings.model_validate(connection.settings)
        new = old
        if data.settings is not None:
            if not isinstance(data.settings, RestApiSettings):
                raise InvalidRequestError("These are not the settings of a REST API connection")
            new = data.settings
        if data.secret is not None:
            secret: str | None = data.secret.get_secret_value()
        elif new.auth.type == "none":
            secret = None
        elif new.auth.type != old.auth.type:
            raise InvalidRequestError(
                f"Signing in with {new.auth.type} needs its secret: give it with the change"
            )
        else:
            secret = _open_secrets(connection, self.secret_box)["secret"]
        _check_secret(new, secret or None)
        connection.settings = new.model_dump()
        secrets = {"secret": secret or ""}
        connection.sealed_secrets = self.secret_box.seal(secrets, connection.id.bytes)

    async def delete(self, project_slug: str, slug: str) -> None:
        connection = await self.get(project_slug, slug, owner=True)
        await self.session.delete(connection)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(
                f"Connection '{slug}' is used by ingestions: delete them, or change them to "
                "use another connection, first"
            ) from None

    async def test(self, project_slug: str, slug: str) -> None:
        """Connects with the connection. Raises SourceError when that fails."""
        connection = await self.get(project_slug, slug, owner=True)
        login = login_of(connection, self.secret_box)
        match login:
            case PostgresLogin():
                await self.sources.check(login)
            case RestApiLogin():
                await self.apis.check(login)
            case _:
                assert_never(login)

    async def list_tables(self, project_slug: str, slug: str, schema: str) -> Sequence[SourceTable]:
        connection = await self.get(project_slug, slug, owner=True)
        if connection.kind != ConnectionKind.POSTGRES:
            raise InvalidRequestError(f"Connection '{slug}' is {connection.kind}: it has no tables")
        login = postgres_login_of(connection, self.secret_box)
        return await self.sources.list_tables(login, schema)

    async def sample(self, project_slug: str, slug: str, data: SampleRequest) -> Sample:
        """The first page of a resource, as an ingestion would read it. Nothing is saved."""
        connection = await self.get(project_slug, slug, owner=True)
        if connection.kind != ConnectionKind.REST_API:
            raise InvalidRequestError(f"Connection '{slug}' is {connection.kind}, not rest_api")
        parent = data.resource.parent
        if parent is not None and (data.parent is None or data.parent.name != parent[0]):
            raise InvalidRequestError(
                f"Resource {data.resource.name} reads from {parent[0]}: send it as the parent"
            )
        login = rest_api_login_of(connection, self.secret_box)
        return await self.apis.sample(login, data.resource, data.parent)

    async def _project(self, slug: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, slug, owner=owner)


def _check_secret(settings: RestApiSettings, secret: str | None) -> None:
    if settings.auth.type == "none" and secret is not None:
        raise InvalidRequestError("Without auth there is no secret to keep: leave it out")
    if settings.auth.type != "none" and not secret:
        raise InvalidRequestError(f"Signing in with {settings.auth.type} needs a secret")


def _open_secrets(connection: Connection, secret_box: SecretBox) -> dict[str, str]:
    return secret_box.open_for(
        connection.sealed_secrets,
        connection.id.bytes,
        f"The secret of connection '{connection.slug}'",
    )


def login_of(connection: Connection, secret_box: SecretBox) -> Login:
    """Everything needed to reach the connection's source, its secret included. Never
    return it to users.

    Raises UnreadableSecretError when the secret cannot be decrypted.
    """
    match connection.kind:
        case ConnectionKind.POSTGRES:
            return postgres_login_of(connection, secret_box)
        case ConnectionKind.REST_API:
            return rest_api_login_of(connection, secret_box)
        case _:
            assert_never(connection.kind)


def postgres_login_of(connection: Connection, secret_box: SecretBox) -> PostgresLogin:
    settings = PostgresSettings.model_validate(connection.settings)
    return PostgresLogin(
        host=settings.host,
        port=settings.port,
        database=settings.database,
        user=settings.user,
        password=_open_secrets(connection, secret_box)["secret"],
        sslmode=settings.sslmode,
    )


def rest_api_login_of(connection: Connection, secret_box: SecretBox) -> RestApiLogin:
    settings = RestApiSettings.model_validate(connection.settings)
    return RestApiLogin(
        base_url=settings.base_url,
        auth=settings.auth,
        headers=settings.headers,
        check_path=settings.check_path,
        secret=_open_secrets(connection, secret_box)["secret"] or None,
    )
