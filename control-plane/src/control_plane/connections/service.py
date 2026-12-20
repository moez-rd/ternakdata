import uuid
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.connections.models import Connection
from control_plane.connections.schemas import ConnectionCreate, ConnectionUpdate, SampleRequest
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError, UpstreamError
from control_plane.projects.models import Project
from control_plane.sealing import SecretBox
from ternakdata_connectors.base import (
    Capability,
    Connector,
    Probe,
    RequestError,
    Sample,
    Settings,
    SourceError,
    SourceObject,
    UnsupportedError,
)
from ternakdata_connectors.registry import connector


class ConnectionService:
    """A project's connections to external systems, as the caller (`principal`) may use them.

    Members see which connections there are; owners manage them, and only owners make the
    control plane connect with one (test, list tables, try a resource), since that uses
    its secret. Each connection's connector, by its kind, does the connecting.
    """

    def __init__(
        self,
        session: AsyncSession,
        probes: Mapping[str, Probe[Any]],
        secret_box: SecretBox,
        principal: Principal,
    ) -> None:
        self.session = session
        self.probes = probes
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
        secret = data.secret.get_secret_value() or None if data.secret is not None else None
        _check_secret(data.settings, secret)
        connection_id = uuid.uuid7()
        connection = Connection(
            id=connection_id,
            project_id=project.id,
            slug=data.slug,
            display_name=data.display_name,
            kind=data.kind,
            settings=data.settings.model_dump(),
            sealed_secrets=self._seal(secret, connection_id),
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
        kind = connector(connection.kind)
        old = kind.settings.model_validate(connection.settings)
        new = old
        if data.settings is not None:
            try:
                new = kind.settings.model_validate(data.settings)
            except ValidationError as exc:
                raise InvalidRequestError(
                    f"These are not the settings of a {kind.title} connection: {_reasons(exc)}"
                ) from None
        if data.secret is not None:
            secret = data.secret.get_secret_value() or None
        elif not new.needs_secret():
            secret = None
        elif not new.keeps_secret(old):
            raise InvalidRequestError(
                "These settings send the secret to another server, or sign in another way: "
                "give a new secret with the change"
            )
        else:
            secret = secret_of(connection, self.secret_box)
        _check_secret(new, secret)
        connection.settings = new.model_dump()
        connection.sealed_secrets = self._seal(secret, connection.id)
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
                f"Connection '{slug}' is used by ingestions: delete them, or change them to "
                "use another connection, first"
            ) from None

    async def test(self, project_slug: str, slug: str) -> None:
        """Connects with the connection. Raises UpstreamError when that fails."""
        connection = await self.get(project_slug, slug, owner=True)
        _capable(connection, "check")
        async with self._probing(connection) as (probe, settings, secret):
            await probe.check(settings, secret)

    async def list_objects(
        self, project_slug: str, slug: str, scope: str | None
    ) -> Sequence[SourceObject]:
        """The tables the connection may read, within `scope` (such as a schema), or the
        default scope when None."""
        connection = await self.get(project_slug, slug, owner=True)
        kind = _capable(connection, "list_objects")
        try:
            checked = kind.reader.scope(scope)
        except ValidationError as exc:
            raise InvalidRequestError(f"Not a scope of {kind.title}: {_reasons(exc)}") from None
        async with self._probing(connection) as (probe, settings, secret):
            return await probe.list_objects(settings, secret, checked)

    async def sample(self, project_slug: str, slug: str, data: SampleRequest) -> Sample:
        """The first page of an item, as an ingestion would read it. Nothing is saved."""
        connection = await self.get(project_slug, slug, owner=True)
        item_model = _capable(connection, "sample").reader.item_model()
        try:
            item = item_model.model_validate(data.item)
            parent = None if data.parent is None else item_model.model_validate(data.parent)
        except ValidationError as exc:
            raise InvalidRequestError(f"Not an item to try: {_reasons(exc)}") from None
        async with self._probing(connection) as (probe, settings, secret):
            return await probe.sample(settings, secret, item, parent)

    @asynccontextmanager
    async def _probing(
        self, connection: Connection
    ) -> AsyncGenerator[tuple[Probe[Any], Settings, str | None]]:
        """The connection's probe, settings and secret. Turns what the probe raises into
        errors for the caller."""
        settings = connector(connection.kind).settings.model_validate(connection.settings)
        secret = secret_of(connection, self.secret_box)
        try:
            yield self.probes[connection.kind], settings, secret
        except SourceError as exc:
            raise UpstreamError(str(exc)) from None
        except RequestError as exc:
            raise InvalidRequestError(str(exc)) from None
        except UnsupportedError as exc:
            raise InvalidRequestError(
                f"Connection '{connection.slug}' is {connection.kind}: it cannot {exc}"
            ) from None

    def _seal(self, secret: str | None, connection_id: uuid.UUID) -> bytes:
        return self.secret_box.seal({"secret": secret or ""}, connection_id.bytes)

    async def _project(self, slug: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, slug, owner=owner)


def _check_secret(settings: Settings, secret: str | None) -> None:
    if not settings.needs_secret() and secret is not None:
        raise InvalidRequestError("These settings take no secret: leave it out")
    if settings.needs_secret() and secret is None:
        raise InvalidRequestError("These settings need a secret")


def _reasons(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(map(str, e['loc'])) or 'settings'}: {e['msg']}" for e in error.errors()
    )


def secret_of(connection: Connection, secret_box: SecretBox) -> str | None:
    """The connection's secret. Never return it to users.

    Raises UnreadableSecretError when it cannot be decrypted.
    """
    secrets = secret_box.open_for(
        connection.sealed_secrets,
        connection.id.bytes,
        f"The secret of connection '{connection.slug}'",
    )
    return secrets["secret"] or None


def _capable(connection: Connection, capability: Capability) -> Connector[Any, Any]:
    """The connection's connector. Raises InvalidRequestError unless it has `capability`."""
    kind = connector(connection.kind)
    if capability not in kind.capabilities:
        raise InvalidRequestError(
            f"Connection '{connection.slug}' is {kind.title}, which lacks the {capability} "
            "capability"
        )
    return kind
