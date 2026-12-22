"""The run-as account: the service account a target or a query endpoint names, to run as."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.errors import InvalidRequestError
from control_plane.projects.models import Project
from control_plane.users.models import User


async def find_run_as(session: AsyncSession, project: Project, account_id: str) -> User:
    """The service account of the project that something is to run as."""
    account = await session.scalar(
        select(User).where(User.project_id == project.id, User.short_id == account_id)
    )
    if account is None:
        raise InvalidRequestError(
            f"Project '{project.display_name}' has no service account '{account_id}'"
        )
    return account


def account_disabled(label: str, account: User) -> str:
    """Why what `label` names cannot run. For the project's members only."""
    return (
        f"{label} runs as service account '{account.name}', which is disabled: an owner "
        "enables it or picks another one"
    )
