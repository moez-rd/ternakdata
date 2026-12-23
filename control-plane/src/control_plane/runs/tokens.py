"""Catalog tokens: the short-lived tokens of runs and query sessions for the catalog
server.

The subject is stable (issuer/subjects.py), and grants decide what it reaches; a claim says
whose token it is. A run's names the run, and its subject is the account the run runs as,
which writes where a grant lets it: it is accepted only while the run is running and not
cancelled, and is renewed by RFC 8693 token exchange (token_endpoint.py). A query session's
only reads, lasts as long as one query may, and is never renewed. Neither is accepted once
its service account is disabled. The volume signer (volumes/signer.py) verifies both before
it signs any request.

Who loses access by a change that the catalog server does not have yet gets no new token
(grants/losses.py).
"""

from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.grants.losses import loss_waits
from control_plane.issuer.service import InvalidTokenError, IssuedToken, Issuer
from control_plane.issuer.subjects import (
    CATALOG_SERVER_AUDIENCE,
    Access,
    ProjectSubject,
    parse_subject,
)
from control_plane.runs.models import Run, RunStatus
from control_plane.users.models import User

RUN_CLAIM = "run_id"
QUERY_CLAIM = "query"

NOT_ACCEPTED = "Only tokens of runs and query sessions are accepted"


class TokenRefused(Exception):
    """The token is not, or no longer, a run's or a query session's. The message is safe to
    show to its holder."""


@dataclass(frozen=True)
class RunToken:
    """A verified token of an active, uncancelled run."""

    run_id: UUID
    subject: ProjectSubject

    def __str__(self) -> str:
        return f"run {self.run_id}"


@dataclass(frozen=True)
class QueryToken:
    """A verified token of a query session."""

    subject: ProjectSubject

    def __str__(self) -> str:
        return f"a query session of {self.subject}"


def issue_run_token(
    issuer: Issuer, run_id: UUID, subject: ProjectSubject, lifetime: timedelta
) -> IssuedToken:
    """A run's token, for the tables and the volumes that `subject`, the service account it
    runs as, writes."""
    return issuer.issue(str(subject), CATALOG_SERVER_AUDIENCE, lifetime, {RUN_CLAIM: str(run_id)})


def issue_query_token(issuer: Issuer, subject: ProjectSubject, lifetime: timedelta) -> IssuedToken:
    """A query session's token, for the tables and the volumes that `subject` reads."""
    return issuer.issue(str(subject), CATALOG_SERVER_AUDIENCE, lifetime, {QUERY_CLAIM: True})


async def verify_catalog_token(
    session: AsyncSession, issuer: Issuer, token: str
) -> RunToken | QueryToken:
    """Verifies `token` for the catalog server: a run token of a running run, or a query
    session's token, unless its service account was disabled."""
    try:
        claims = issuer.verify(token, CATALOG_SERVER_AUDIENCE)
    except InvalidTokenError:
        raise TokenRefused("The token is not valid or has expired") from None
    try:
        subject = parse_subject(str(claims["sub"]))
        run_id = UUID(str(claims[RUN_CLAIM])) if RUN_CLAIM in claims else None
    except KeyError, ValueError:
        raise TokenRefused(NOT_ACCEPTED) from None
    match subject:
        case ProjectSubject(access=Access.WRITE, is_service_account=True) if run_id is not None:
            await _check_running(session, run_id)
            await _check_enabled(session, subject)
            return RunToken(run_id, subject)
        case ProjectSubject(access=Access.READ) if (
            run_id is None and claims.get(QUERY_CLAIM) is True
        ):
            await _check_enabled(session, subject)
            return QueryToken(subject)
    raise TokenRefused(NOT_ACCEPTED)


async def _check_running(session: AsyncSession, run_id: UUID) -> None:
    # Columns, not the Run: the session may hold one that is out of date.
    row = (
        await session.execute(select(Run.status, Run.cancel_requested_at).where(Run.id == run_id))
    ).one_or_none()
    if row is None or row.status != RunStatus.RUNNING:
        raise TokenRefused(f"Run {run_id} is not running")
    if row.cancel_requested_at is not None:
        raise TokenRefused(f"Run {run_id} was cancelled")


async def _check_enabled(session: AsyncSession, subject: ProjectSubject) -> None:
    """Refuses the token of a service account that was disabled, or deleted."""
    if not subject.is_service_account:
        return
    enabled = await session.scalar(select(User.enabled).where(User.id == subject.user_id))
    if not enabled:
        raise TokenRefused("The token's service account is disabled")


async def renew_run_token(
    session: AsyncSession, issuer: Issuer, token: str, lifetime: timedelta
) -> IssuedToken:
    """A new token like `token`, while it is a valid run token for a running run, and no loss of
    access of its account waits."""
    verified = await verify_catalog_token(session, issuer, token)
    if not isinstance(verified, RunToken):
        raise TokenRefused("Only run tokens are renewed")
    if await loss_waits(session, verified.subject):
        raise TokenRefused(
            f"The access of the account of run {verified.run_id} was reduced, and the catalog "
            "server does not have that yet"
        )
    return issue_run_token(issuer, verified.run_id, verified.subject, lifetime)
