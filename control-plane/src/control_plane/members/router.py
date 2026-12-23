from uuid import UUID

from fastapi import APIRouter, Response, status

from control_plane.deps import MAY_WAIT, MemberServiceDep, say_if_waiting
from control_plane.members.schemas import MemberAdd, MemberRead, MemberUpdate

router = APIRouter(prefix="/projects/{project_id}/members", tags=["members"])


@router.get("")
async def list_members(project_id: str, service: MemberServiceDep) -> list[MemberRead]:
    return list(await service.list(project_id))


@router.post("", status_code=status.HTTP_201_CREATED, responses=MAY_WAIT)
async def add_member(
    project_id: str, data: MemberAdd, service: MemberServiceDep, response: Response
) -> MemberRead:
    member = await service.add(project_id, data)
    say_if_waiting(response, service.applier)
    return member


@router.patch("/{user_id}", responses=MAY_WAIT)
async def update_member(
    project_id: str,
    user_id: UUID,
    data: MemberUpdate,
    service: MemberServiceDep,
    response: Response,
) -> MemberRead:
    member = await service.update(project_id, user_id, data)
    say_if_waiting(response, service.applier)
    return member


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT, responses=MAY_WAIT)
async def remove_member(
    project_id: str, user_id: UUID, service: MemberServiceDep, response: Response
) -> None:
    await service.remove(project_id, user_id)
    say_if_waiting(response, service.applier)
