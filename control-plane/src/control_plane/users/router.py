from uuid import UUID

from fastapi import APIRouter, Response, status

from control_plane.deps import MAY_WAIT, UserServiceDep, say_if_waiting
from control_plane.users.schemas import UserCreate, UserRead, UserUpdate

router = APIRouter(prefix="/users", tags=["users"])


@router.get("")
async def list_users(service: UserServiceDep) -> list[UserRead]:
    return [UserRead.model_validate(u) for u in await service.list()]


@router.post("", status_code=status.HTTP_201_CREATED, responses=MAY_WAIT)
async def create_user(data: UserCreate, service: UserServiceDep, response: Response) -> UserRead:
    user = await service.create(data)
    say_if_waiting(response, service.applier)
    return UserRead.model_validate(user)


@router.patch("/{user_id}", responses=MAY_WAIT)
async def update_user(
    user_id: UUID, data: UserUpdate, service: UserServiceDep, response: Response
) -> UserRead:
    user = await service.update(user_id, data)
    say_if_waiting(response, service.applier)
    return UserRead.model_validate(user)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT, responses=MAY_WAIT)
async def delete_user(user_id: UUID, service: UserServiceDep, response: Response) -> None:
    await service.delete(user_id)
    say_if_waiting(response, service.applier)
