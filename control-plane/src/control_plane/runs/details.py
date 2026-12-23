"""Who sees a run's details: its parameters, error, result, log and output, which can hold data.

Only people who may use the account the run runs as. Every other member of the project sees
the rest: its status, times, cause, who started it, its attempt, its code version or commit,
its main file, and the grant it misses when it could not start for that. Whoever started the
run gets no exception.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import UsableAccounts, is_owner, require_use
from control_plane.auth.principal import Principal
from control_plane.errors import ForbiddenError
from control_plane.runs.models import Run
from control_plane.users.models import User


def _account(run: Run) -> User | None:
    """The account whose users see the details: the one the run recorded, whatever its target
    runs as now, and until it starts its target's. None when a run that started has none on
    record, as once the account is deleted: then only owners see them."""
    if run.run_as is not None:
        return run.run_as
    return run.target.run_as if run.started_at is None else None


def details_visible(run: Run, usable: UsableAccounts) -> bool:
    account = _account(run)
    return usable.every if account is None else account.id in usable


async def require_details(
    session: AsyncSession, principal: Principal, run: Run, action: str
) -> None:
    """Refuses the caller, a member of the run's project, when they may not see its details."""
    account = _account(run)
    if account is not None:
        await require_use(session, principal, account, action)
    elif not await is_owner(session, principal, run.target.project_id):
        raise ForbiddenError(
            f"Only project owners can {action}: the run has no service account on record"
        )
