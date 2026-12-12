"""Tokens for platform admins to debug the catalog server (Lakekeeper) through its APIs.

People reach data only through Ternakdata. This is the one exception: a platform admin
gets a short token for a subject of their own, which Lakekeeper's audit log names, and
each one given out is logged here.
"""

import logging
from datetime import datetime, timedelta

from fastapi import APIRouter, status
from pydantic import BaseModel

from control_plane.access import require_platform_admin
from control_plane.auth.deps import PrincipalDep
from control_plane.deps import CatalogServerDep, IssuerDep
from control_plane.errors import ConflictError
from control_plane.issuer.subjects import CATALOG_SERVER_AUDIENCE, admin_subject

logger = logging.getLogger(__name__)

# Not renewable: the token exchange renews only run tokens.
TOKEN_LIFETIME = timedelta(minutes=15)

router = APIRouter(prefix="/catalog-server", tags=["catalog server"])


class CatalogServerToken(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    expires_in: int
    expires_at: datetime
    # Lakekeeper's user id for it is `oidc~` followed by this.
    subject: str


@router.post("/tokens", status_code=status.HTTP_201_CREATED)
async def issue_token(
    principal: PrincipalDep, issuer: IssuerDep, catalog_server: CatalogServerDep
) -> CatalogServerToken:
    """A 15-minute token for the catalog server's management and Iceberg REST APIs, with
    every right there. Platform admins only."""
    require_platform_admin(principal, "get catalog server tokens")
    if principal.user_id is None:
        raise ConflictError(
            "Catalog server tokens are for platform admins who log in: configure an IdP"
        )
    subject = admin_subject(principal.user_id)
    # Normally granted already; again here, in case the role came from PLATFORM_ADMINS
    # at login, which does not reach the catalog server.
    await catalog_server.set_operator(subject, True)
    token = issuer.issue(subject, CATALOG_SERVER_AUDIENCE, TOKEN_LIFETIME)
    logger.warning(
        "Catalog server token issued to %s (subject %s), valid until %s",
        principal.username,
        subject,
        token.expires_at.isoformat(),
    )
    return CatalogServerToken(
        access_token=token.value,
        expires_in=token.expires_in(),
        expires_at=token.expires_at,
        subject=subject,
    )
