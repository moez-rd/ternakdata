import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import require_platform_admin
from control_plane.auth.principal import Principal
from control_plane.errors import NotFoundError
from control_plane.oauth.models import Authorization, ConnectedApp, McpClient
from control_plane.oauth.schemas import (
    AuthorizationRead,
    ConnectedAppRead,
    DecisionRead,
    McpClientCreate,
    McpClientRead,
)
from control_plane.oauth.tokens import SCOPE, issue_code

EXPIRED = "This sign-in request has expired or was already answered: start it again in the app"


def redirect_back(authorization: Authorization, params: Mapping[str, str]) -> str:
    """The client's redirect URI with `params`, its state and our issuer (RFC 9207)."""
    extra = dict(params)
    if authorization.state is not None:
        extra["state"] = authorization.state
    extra["iss"] = authorization.issuer
    return with_query(authorization.redirect_uri, extra)


def with_query(url: str, params: Mapping[str, str]) -> str:
    """`url` with `params` added to its own query."""
    parts = urlsplit(url)
    query = urlencode([*parse_qsl(parts.query, keep_blank_values=True), *params.items()])
    return urlunsplit(parts._replace(query=query))


def is_registered(client_id: str) -> bool:
    """Whether `client_id` is that of a client a platform admin registered."""
    try:
        uuid.UUID(client_id)
    except ValueError:
        return False
    return True


async def remembered_app(
    db: AsyncSession, user_id: uuid.UUID, client_id: str
) -> ConnectedApp | None:
    return await db.scalar(
        select(ConnectedApp).where(
            ConnectedApp.user_id == user_id, ConnectedApp.client_id == client_id
        )
    )


class OAuthService:
    """The consent page, a person's connected apps, and the MCP clients platform admins
    register. Everyone sees and decides only their own."""

    def __init__(self, session: AsyncSession, principal: Principal) -> None:
        self.session = session
        self.principal = principal

    # --- Consent ----------------------------------------------------------------------------

    async def get_authorization(self, authorization_id: uuid.UUID) -> AuthorizationRead:
        authorization = await self._pending(authorization_id)
        return AuthorizationRead(
            id=authorization.id,
            client_id=authorization.client_id,
            client_name=authorization.client_name,
            registered=is_registered(authorization.client_id),
            redirect_uri=authorization.redirect_uri,
            scope=SCOPE,
        )

    async def decide(self, authorization_id: uuid.UUID, allow: bool) -> DecisionRead:
        """Answers the consent page. Either way the request is used up."""
        authorization = await self._pending(authorization_id)
        if not allow:
            await self.session.delete(authorization)
            await self.session.commit()
            denied = {"error": "access_denied", "error_description": "The person said no"}
            return DecisionRead(redirect_to=redirect_back(authorization, denied))
        await self._connect(authorization)
        code = await issue_code(self.session, authorization)
        return DecisionRead(redirect_to=redirect_back(authorization, {"code": code}))

    async def _pending(self, authorization_id: uuid.UUID) -> Authorization:
        authorization = await self.session.get(Authorization, authorization_id)
        if (
            authorization is None
            or authorization.user_id != self.principal.user_id
            or authorization.code_hash is not None
            or authorization.expires_at <= datetime.now(UTC)
        ):
            raise NotFoundError(EXPIRED)
        return authorization

    async def _connect(self, authorization: Authorization) -> None:
        """Remembers the consent: the app is connected from now on."""
        app = await remembered_app(self.session, authorization.user_id, authorization.client_id)
        if app is not None:
            app.client_name = authorization.client_name
            return
        self.session.add(
            ConnectedApp(
                user_id=authorization.user_id,
                client_id=authorization.client_id,
                client_name=authorization.client_name,
            )
        )
        try:
            await self.session.flush()
        except IntegrityError:
            # Connected meanwhile, from another tab: that consent counts too.
            await self.session.rollback()

    # --- Connected apps ---------------------------------------------------------------------

    async def list_apps(self) -> Sequence[ConnectedApp]:
        return (
            await self.session.scalars(
                select(ConnectedApp)
                .where(ConnectedApp.user_id == self.principal.user_id)
                .order_by(ConnectedApp.created_at.desc(), ConnectedApp.id)
            )
        ).all()

    async def disconnect(self, app_id: uuid.UUID) -> None:
        """Forgets the consent and revokes the app's tokens, at once."""
        app = await self.session.get(ConnectedApp, app_id)
        if app is None or app.user_id != self.principal.user_id:
            raise NotFoundError(f"Connected app '{app_id}' not found")
        await self.session.delete(app)
        await self.session.commit()

    # --- MCP clients ------------------------------------------------------------------------

    async def list_clients(self) -> list[McpClientRead]:
        self._require_admin()
        clients = await self.session.scalars(
            select(McpClient).order_by(McpClient.name, McpClient.id)
        )
        return [_client(c) for c in clients]

    async def create_client(self, data: McpClientCreate) -> McpClientRead:
        self._require_admin()
        client = McpClient(
            name=data.name,
            redirect_uris=list(dict.fromkeys(data.redirect_uris)),
            created_by=self.principal.user_id,
        )
        self.session.add(client)
        await self.session.commit()
        return _client(client)

    async def delete_client(self, client_id: uuid.UUID) -> None:
        """Deletes it: everyone's connections of it and their tokens go with it."""
        self._require_admin()
        client = await self.session.get(McpClient, client_id)
        if client is None:
            raise NotFoundError(f"MCP client '{client_id}' not found")
        key = str(client.id)
        await self.session.execute(delete(ConnectedApp).where(ConnectedApp.client_id == key))
        await self.session.execute(delete(Authorization).where(Authorization.client_id == key))
        await self.session.delete(client)
        await self.session.commit()

    def _require_admin(self) -> None:
        require_platform_admin(self.principal, "manage MCP clients")


def _client(client: McpClient) -> McpClientRead:
    return McpClientRead(
        client_id=str(client.id),
        name=client.name,
        redirect_uris=client.redirect_uris,
        created_at=client.created_at,
    )


def connected_app(app: ConnectedApp) -> ConnectedAppRead:
    return ConnectedAppRead.model_validate(app)
