import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.connections.models import Connection
from control_plane.connections.schemas import ConnectionCreate, ConnectionUpdate, PostgresSettings
from control_plane.errors import ConflictError, NotFoundError
from control_plane.ports import PostgresLogin, SourceDatabase, SourceTable
from control_plane.projects.models import Project
from control_plane.sealing import SecretBox


class ConnectionService:
    """A project's connections to sources of data, as the caller (`principal`) may use them.

    Members see which connections there are; owners manage them, and only owners make the
    control plane connect with one (test, list tables), since that uses its password.
    """

    def __init__(
        self,
        session: AsyncSession,
        sources: SourceDatabase,
        secret_box: SecretBox,
        principal: Principal,
    ) -> None:
        self.session = session
        self.sources = sources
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
        connection = Connection(
            id=connection_id,
            project_id=project.id,
            slug=data.slug,
            display_name=data.display_name,
            kind=data.kind,
            settings=data.settings.model_dump(),
            sealed_secrets=self._seal(connection_id, data.password.get_secret_value()),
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
        if data.settings is not None:
            connection.settings = data.settings.model_dump()
        if data.password is not None:
            connection.sealed_secrets = self._seal(connection.id, data.password.get_secret_value())
        await self.session.commit()
        return connection

    async def delete(self, project_slug: str, slug: str) -> None:
        connection = await self.get(project_slug, slug, owner=True)
        await self.session.delete(connection)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(
                f"Connection '{slug}' is used by pipelines: delete them, or change them to "
                "use another connection, first"
            ) from None

    async def test(self, project_slug: str, slug: str) -> None:
        """Connects with the connection. Raises SourceError when that fails."""
        connection = await self.get(project_slug, slug, owner=True)
        await self.sources.check(login_of(connection, self.secret_box))

    async def list_tables(self, project_slug: str, slug: str, schema: str) -> Sequence[SourceTable]:
        connection = await self.get(project_slug, slug, owner=True)
        return await self.sources.list_tables(login_of(connection, self.secret_box), schema)

    def _seal(self, connection_id: uuid.UUID, password: str) -> bytes:
        return self.secret_box.seal({"password": password}, connection_id.bytes)

    async def _project(self, slug: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, slug, owner=owner)


def login_of(connection: Connection, secret_box: SecretBox) -> PostgresLogin:
    """Everything needed to connect, the password included. Never return it to users.

    Raises ValueError when the password cannot be decrypted (SECRETS_ENCRYPTION_KEY changed).
    """
    settings = PostgresSettings.model_validate(connection.settings)
    secrets = secret_box.open(connection.sealed_secrets, connection.id.bytes)
    return PostgresLogin(
        host=settings.host,
        port=settings.port,
        database=settings.database,
        user=settings.user,
        password=secrets["password"],
        sslmode=settings.sslmode,
    )
