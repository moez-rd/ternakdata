from uuid import UUID

from fastapi import APIRouter, Response, status

from control_plane.deps import MAY_WAIT, GroupServiceDep, say_if_waiting
from control_plane.groups.schemas import GroupCreate, GroupRead, GroupUpdate

router = APIRouter(prefix="/projects/{project_id}/groups", tags=["groups"])


@router.get("")
async def list_groups(project_id: str, service: GroupServiceDep) -> list[GroupRead]:
    """The project's groups with their members, by name. Owners only. The built-in group, all
    people, is not among them."""
    return list(await service.list(project_id))


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_group(project_id: str, data: GroupCreate, service: GroupServiceDep) -> GroupRead:
    """Makes a group without members or grants. Owners only."""
    return await service.create(project_id, data)


@router.patch("/{group_id}")
async def rename_group(
    project_id: str, group_id: str, data: GroupUpdate, service: GroupServiceDep
) -> GroupRead:
    """Owners only. Its members and grants stay."""
    return await service.rename(project_id, group_id, data)


@router.delete("/{group_id}", status_code=status.HTTP_204_NO_CONTENT, responses=MAY_WAIT)
async def delete_group(
    project_id: str, group_id: str, service: GroupServiceDep, response: Response
) -> None:
    """Deletes the group and its grants. Owners only. Its members keep what their own grants
    and other groups give them."""
    await service.delete(project_id, group_id)
    say_if_waiting(response, service.applier)


@router.put(
    "/{group_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT, responses=MAY_WAIT
)
async def add_group_member(
    project_id: str, group_id: str, user_id: UUID, service: GroupServiceDep, response: Response
) -> None:
    """Puts a member of the project, a person or a service account, in the group. Owners only.
    They have what its grants give at once."""
    await service.add_member(project_id, group_id, user_id)
    say_if_waiting(response, service.applier)


@router.delete(
    "/{group_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT, responses=MAY_WAIT
)
async def remove_group_member(
    project_id: str, group_id: str, user_id: UUID, service: GroupServiceDep, response: Response
) -> None:
    """Takes someone out of the group. Owners only. What only its grants gave them goes at
    once."""
    await service.remove_member(project_id, group_id, user_id)
    say_if_waiting(response, service.applier)
