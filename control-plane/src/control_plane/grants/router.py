from fastapi import APIRouter, Response, status

from control_plane.deps import MAY_WAIT, GrantServiceDep, say_if_waiting
from control_plane.grants.schemas import AccessChangeRead, GrantGive, GrantRead

router = APIRouter(prefix="/projects/{project_id}/grants", tags=["grants"])


@router.get("")
async def list_grants(project_id: str, service: GrantServiceDep) -> list[GrantRead]:
    """The project's grants. Owners only. Owners and platform admins read every catalog
    without one."""
    return [GrantRead.of(grant) for grant in await service.list(project_id)]


@router.get("/waiting")
async def list_waiting_changes(project_id: str, service: GrantServiceDep) -> list[AccessChangeRead]:
    """The project's changes of people, groups and grants that the catalog server does not have
    yet, oldest first. Owners only."""
    return list(await service.list_waiting(project_id))


@router.put("", responses=MAY_WAIT)
async def give_grant(
    project_id: str, data: GrantGive, service: GrantServiceDep, response: Response
) -> GrantRead:
    """Gives a person, service account or group of the project, or all its people, access. Owners
    only. It replaces what the receiver has on the object, and works at once."""
    grant = await service.give(project_id, data)
    say_if_waiting(response, service.applier)
    return GrantRead.of(grant)


@router.delete("/{grant_id}", status_code=status.HTTP_204_NO_CONTENT, responses=MAY_WAIT)
async def take_grant(
    project_id: str, grant_id: str, service: GrantServiceDep, response: Response
) -> None:
    """Takes access away. Owners only. Works at once, also for a running run: at most
    a query that already reads its tables finishes."""
    await service.take(project_id, grant_id)
    say_if_waiting(response, service.applier)
