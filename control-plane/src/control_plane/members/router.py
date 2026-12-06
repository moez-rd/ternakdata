from uuid import UUID

from fastapi import APIRouter, status

from control_plane.deps import MemberServiceDep
from control_plane.members.schemas import MemberAdd, MemberRead, MemberUpdate

router = APIRouter(prefix="/projects/{project_slug}/members", tags=["members"])


@router.get("")
async def list_members(project_slug: str, service: MemberServiceDep) -> list[MemberRead]:
    return list(await service.list(project_slug))


@router.post("", status_code=status.HTTP_201_CREATED)
async def add_member(project_slug: str, data: MemberAdd, service: MemberServiceDep) -> MemberRead:
    return await service.add(project_slug, data)


@router.patch("/{user_id}")
async def update_member(
    project_slug: str, user_id: UUID, data: MemberUpdate, service: MemberServiceDep
) -> MemberRead:
    return await service.update(project_slug, user_id, data)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(project_slug: str, user_id: UUID, service: MemberServiceDep) -> None:
    await service.remove(project_slug, user_id)
