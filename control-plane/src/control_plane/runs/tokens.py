"""Run tokens: a run's short-lived tokens for the catalog server, one per catalog.

The subject is stable (issuer/subjects.py); a claim names the run, so a token is renewed
(RFC 8693 token exchange, issuer/router.py), and signs volume requests
(volumes/signer.py), only while its run is running.
"""

from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.issuer.service import IssuedToken, Issuer
from control_plane.issuer.subjects import CATALOG_SERVER_AUDIENCE, Access, catalog_subject
from control_plane.runs.models import Run, RunStatus

RUN_CLAIM = "run_id"


class RunTokenRefused(Exception):
    """The token is not, or no longer, a run's. The message is safe to show to its holder."""


def issue_run_token(
    issuer: Issuer, run_id: UUID, catalog_id: UUID, access: Access, lifetime: timedelta
) -> IssuedToken:
    return issuer.issue(
        catalog_subject(catalog_id, access),
        CATALOG_SERVER_AUDIENCE,
        lifetime,
        {RUN_CLAIM: str(run_id)},
    )


async def running_run(session: AsyncSession, claims: dict[str, object]) -> UUID:
    """The run that the token with `claims` (verified already) names, while it runs."""
    try:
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
    return run_id


async def renew_run_token(
    session: AsyncSession, claims: dict[str, object], issuer: Issuer, lifetime: timedelta
) -> IssuedToken:
    """A new token like the one with `claims` (verified already), while its run runs."""
    run_id = await running_run(session, claims)
    return issuer.issue(
        str(claims["sub"]), CATALOG_SERVER_AUDIENCE, lifetime, {RUN_CLAIM: str(run_id)}
    )
