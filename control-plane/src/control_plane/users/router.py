from uuid import UUID

from fastapi import APIRouter, status

from control_plane.deps import UserServiceDep
from control_plane.users.schemas import UserCreate, UserRead, UserUpdate

router = APIRouter(prefix="/users", tags=["users"])


@router.get("")
async def list_users(service: UserServiceDep) -> list[UserRead]:
    return [UserRead.model_validate(u) for u in await service.list()]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_user(data: UserCreate, service: UserServiceDep) -> UserRead:
    return UserRead.model_validate(await service.create(data))


@router.patch("/{user_id}")
async def update_user(user_id: UUID, data: UserUpdate, service: UserServiceDep) -> UserRead:
    return UserRead.model_validate(await service.update(user_id, data))


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(user_id: UUID, service: UserServiceDep) -> None:
    await service.delete(user_id)
