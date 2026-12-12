"""The MCP server's authorization server: who may sign in as whom, and their tokens.

Only SHA-256 hashes of codes and tokens are kept: a database leak hands out nothing live.
"""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    ARRAY,
    DateTime,
    Enum,
    ForeignKey,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base

# Long enough for a Client ID Metadata Document URL.
CLIENT_ID_LENGTH = 2048


class McpClient(Base):
    """An MCP client a platform admin registered by hand, for agents that cannot publish a
    Client ID Metadata Document. Public: it proves nothing but its redirect URIs."""

    __tablename__ = "mcp_clients"
    __mapper_args__ = {"eager_defaults": True}

    # Its client_id is this id.
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    name: Mapped[str] = mapped_column(String(100))
    redirect_uris: Mapped[list[str]] = mapped_column(ARRAY(Text))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ConnectedApp(Base):
    """An MCP client a person let act as them: their consent, remembered. Its tokens go
    with it, so disconnecting it signs the agent out at once."""

    __tablename__ = "connected_apps"
    __table_args__ = (UniqueConstraint("user_id", "client_id"),)
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    client_id: Mapped[str] = mapped_column(String(CLIENT_ID_LENGTH))
    # As the client called itself at consent.
    client_name: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Updated at most once a minute (see oauth.tokens.LAST_USED_EVERY).
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TokenKind(StrEnum):
    ACCESS = "access"
    REFRESH = "refresh"


class OAuthToken(Base):
    """An access or refresh token of a connected app."""

    __tablename__ = "oauth_tokens"

    token_hash: Mapped[bytes] = mapped_column(LargeBinary(32), primary_key=True)
    app_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("connected_apps.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[TokenKind] = mapped_column(
        Enum(
            TokenKind,
            name="kind",
            native_enum=False,
            create_constraint=True,
            length=10,
            values_callable=lambda kinds: [k.value for k in kinds],
        )
    )
    # The URL of the MCP server: the only place the token counts (its audience).
    resource: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    # A refresh token is used once. Using it again revokes every token of its app.
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Authorization(Base):
    """One run of the authorization code flow, from /oauth/authorize to the token: waiting
    for consent, then holding the code until the client trades it in once."""

    __tablename__ = "oauth_authorizations"
    __mapper_args__ = {"eager_defaults": True}

    # In the consent page's URL. Used once: the decision deletes the row or sets the code.
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    # Who signed in: only they may decide.
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    client_id: Mapped[str] = mapped_column(String(CLIENT_ID_LENGTH))
    client_name: Mapped[str] = mapped_column(String(255))
    redirect_uri: Mapped[str] = mapped_column(Text)
    # The client's own state, sent back unchanged.
    state: Mapped[str | None] = mapped_column(Text)
    code_challenge: Mapped[str] = mapped_column(String(128))
    resource: Mapped[str] = mapped_column(Text)
    # Our identifier as the client found it (`iss` in the response, RFC 9207).
    issuer: Mapped[str] = mapped_column(Text)
    code_hash: Mapped[bytes | None] = mapped_column(LargeBinary(32), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
