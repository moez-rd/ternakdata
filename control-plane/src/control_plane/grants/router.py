from fastapi import APIRouter, status

from control_plane.deps import GrantServiceDep
from control_plane.grants.schemas import GrantGive, GrantRead

router = APIRouter(prefix="/projects/{project_id}/grants", tags=["grants"])


@router.get("")
async def list_grants(project_id: str, service: GrantServiceDep) -> list[GrantRead]:
    """The project's grants. Owners only. Owners and platform admins read every catalog
    without one."""
    return [GrantRead.of(grant) for grant in await service.list(project_id)]


@router.put("")
async def give_grant(project_id: str, data: GrantGive, service: GrantServiceDep) -> GrantRead:
    """Gives a person or service account of the project, or all its people, access. Owners
    only. It replaces what the receiver has on the object, and works at once."""
    return GrantRead.of(await service.give(project_id, data))


@router.delete("/{grant_id}", status_code=status.HTTP_204_NO_CONTENT)
async def take_grant(project_id: str, grant_id: str, service: GrantServiceDep) -> None:
    """Takes access away. Owners only. Works at once, also for a running run: at most
    a query that already reads its tables finishes."""
    await service.take(project_id, grant_id)
