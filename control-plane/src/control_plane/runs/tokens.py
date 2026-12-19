"""Run tokens: a run's short-lived tokens for the catalog server, one per catalog.

The subject is stable (issuer/subjects.py); a claim names the run. This module issues,
verifies, and renews run tokens (RFC 8693 token exchange, issuer/router.py), and the
volume signer (volumes/signer.py) verifies them before signing any request. A token is
accepted only while its run is running and not cancelled.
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


class RunTokenRefused(Exception):
    """The token is not, or no longer, a run's. The message is safe to show to its holder."""


@dataclass(frozen=True)
class RunToken:
    """A verified run token for an active, uncancelled run."""

    run_id: UUID
    catalog_id: UUID
    access: Access


def issue_run_token(
    issuer: Issuer, run_id: UUID, catalog_id: UUID, access: Access, lifetime: timedelta
) -> IssuedToken:
    return issuer.issue(
        catalog_subject(catalog_id, access),
        CATALOG_SERVER_AUDIENCE,
        lifetime,
        {RUN_CLAIM: str(run_id)},
    )


async def verify_run_token(session: AsyncSession, issuer: Issuer, token: str) -> RunToken:
    """Verifies `token` for the catalog server, its catalog subject, and its running run."""
    try:
        claims = issuer.verify(token, CATALOG_SERVER_AUDIENCE)
    except InvalidTokenError:
        raise RunTokenRefused("The token is not valid or has expired") from None
    try:
        catalog_id, access = parse_catalog_subject(str(claims["sub"]))
        run_id = UUID(str(claims[RUN_CLAIM]))
    except KeyError, ValueError:
        raise RunTokenRefused("Only run tokens are accepted") from None
    # Columns, not the Run: the session may hold one that is out of date.
    row = (
        await session.execute(select(Run.status, Run.cancel_requested_at).where(Run.id == run_id))
    ).one_or_none()
    if row is None or row.status != RunStatus.RUNNING:
        raise RunTokenRefused(f"Run {run_id} is not running")
    if row.cancel_requested_at is not None:
        raise RunTokenRefused(f"Run {run_id} was cancelled")
    return RunToken(run_id=run_id, catalog_id=catalog_id, access=access)


async def renew_run_token(
    session: AsyncSession, issuer: Issuer, token: str, lifetime: timedelta
) -> IssuedToken:
    """A new token like `token`, while it is a valid run token for a running run."""
    verified = await verify_run_token(session, issuer, token)
    return issue_run_token(issuer, verified.run_id, verified.catalog_id, verified.access, lifetime)
