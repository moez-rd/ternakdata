from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, LargeBinary, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base


class SigningKey(Base):
    """A key the issuer signs tokens with. The control plane makes, rotates and deletes
    them itself (issuer/keys.py)."""

    __tablename__ = "signing_keys"

    # The `kid` in the header of every token the key signs.
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # The public key as a JWK, as the JWKS publishes it.
    public_jwk: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # The private key (PEM), sealed with SECRETS_ENCRYPTION_KEY and bound to this row.
    private_key: Mapped[bytes] = mapped_column(LargeBinary)
    # It signs from then on, until a newer key's signs_from. Published from created_at.
    signs_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
