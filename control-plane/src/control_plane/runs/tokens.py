"""Catalog tokens: the short-lived tokens of runs and query sessions for the catalog
server, one per catalog.

The subject is stable (issuer/subjects.py); a claim says whose token it is. A run's names
the run: it is accepted only while its run is running and not cancelled, and is renewed
by RFC 8693 token exchange (issuer/router.py). A query session's only reads, and lasts
as long as one query may: it is never renewed. The volume signer (volumes/signer.py)
verifies both before it signs any request.
"""

from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.issuer.service import InvalidTokenError, IssuedToken, Issuer
from control_plane.issuer.subjects import (
    CATALOG_SERVER_AUDIENCE,
    Access,
    catalog_subject,
    parse_catalog_subject,
)
from control_plane.runs.models import Run, RunStatus

RUN_CLAIM = "run_id"
QUERY_CLAIM = "query"


class TokenRefused(Exception):
    """The token is not, or no longer, a run's or a query session's. The message is safe to
    show to its holder."""


@dataclass(frozen=True)
class CatalogToken:
    """A verified token of an active, uncancelled run, or of a query session."""

    catalog_id: UUID
    access: Access
    # None for a query session's.
    run_id: UUID | None

    def __str__(self) -> str:
        return f"run {self.run_id}" if self.run_id is not None else "a query session"


def issue_run_token(
    issuer: Issuer, run_id: UUID, catalog_id: UUID, access: Access, lifetime: timedelta
) -> IssuedToken:
    return issuer.issue(
        catalog_subject(catalog_id, access),
        CATALOG_SERVER_AUDIENCE,
        lifetime,
        {RUN_CLAIM: str(run_id)},
    )


def issue_query_token(issuer: Issuer, catalog_id: UUID, lifetime: timedelta) -> IssuedToken:
    """A query session's token: the catalog's reader, for its tables and its volumes."""
    return issuer.issue(
        catalog_subject(catalog_id, Access.READER),
        CATALOG_SERVER_AUDIENCE,
        lifetime,
        {QUERY_CLAIM: True},
    )


async def verify_catalog_token(session: AsyncSession, issuer: Issuer, token: str) -> CatalogToken:
    """Verifies `token` for the catalog server and its catalog subject: a run token of a
    running run, or a query session's reader token."""
    try:
        claims = issuer.verify(token, CATALOG_SERVER_AUDIENCE)
    except InvalidTokenError:
        raise TokenRefused("The token is not valid or has expired") from None
    try:
        catalog_id, access = parse_catalog_subject(str(claims["sub"]))
    except KeyError, ValueError:
        raise TokenRefused("Only tokens of runs and query sessions are accepted") from None
    if RUN_CLAIM not in claims:
        if claims.get(QUERY_CLAIM) is not True or access != Access.READER:
            raise TokenRefused("Only tokens of runs and query sessions are accepted")
        return CatalogToken(catalog_id=catalog_id, access=access, run_id=None)
    try:
        run_id = UUID(str(claims[RUN_CLAIM]))
    except ValueError:
        raise TokenRefused("Only tokens of runs and query sessions are accepted") from None
    # Columns, not the Run: the session may hold one that is out of date.
    row = (
        await session.execute(select(Run.status, Run.cancel_requested_at).where(Run.id == run_id))
    ).one_or_none()
    if row is None or row.status != RunStatus.RUNNING:
        raise TokenRefused(f"Run {run_id} is not running")
    if row.cancel_requested_at is not None:
        raise TokenRefused(f"Run {run_id} was cancelled")
    return CatalogToken(catalog_id=catalog_id, access=access, run_id=run_id)


async def renew_run_token(
    session: AsyncSession, issuer: Issuer, token: str, lifetime: timedelta
) -> IssuedToken:
    """A new token like `token`, while it is a valid run token for a running run."""
    verified = await verify_catalog_token(session, issuer, token)
    if verified.run_id is None:
        raise TokenRefused("Only run tokens are renewed")
    return issue_run_token(issuer, verified.run_id, verified.catalog_id, verified.access, lifetime)
