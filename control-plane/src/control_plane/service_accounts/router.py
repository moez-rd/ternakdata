from uuid import UUID

from fastapi import APIRouter, Response, status

from control_plane.deps import MAY_WAIT, ServiceAccountServiceDep, say_if_waiting
from control_plane.members.schemas import MemberRead
from control_plane.service_accounts.schemas import (
    ServiceAccountCreate,
    ServiceAccountDetail,
    ServiceAccountRead,
    ServiceAccountUpdate,
    TokenCreate,
    TokenCreated,
    TokenRead,
)

router = APIRouter(prefix="/projects/{project_id}/service-accounts", tags=["service accounts"])


@router.get("")
async def list_service_accounts(
    project_id: str, service: ServiceAccountServiceDep
) -> list[ServiceAccountRead]:
    return [ServiceAccountRead.model_validate(a) for a in await service.list(project_id)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_service_account(
    project_id: str, data: ServiceAccountCreate, service: ServiceAccountServiceDep
) -> ServiceAccountRead:
    """Creates it as a member of the project. Owners only."""
    return ServiceAccountRead.model_validate(await service.create(project_id, data))


@router.get("/{account_id}")
async def get_service_account(
    project_id: str, account_id: str, service: ServiceAccountServiceDep
) -> ServiceAccountDetail:
    return await service.get(project_id, account_id)


@router.patch("/{account_id}")
async def update_service_account(
    project_id: str,
    account_id: str,
    data: ServiceAccountUpdate,
    service: ServiceAccountServiceDep,
) -> ServiceAccountRead:
    """Renames, disables or enables it; what it may reach stays. Owners only."""
    return ServiceAccountRead.model_validate(await service.update(project_id, account_id, data))


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT, responses=MAY_WAIT)
async def delete_service_account(
    project_id: str, account_id: str, service: ServiceAccountServiceDep, response: Response
) -> None:
    """Deletes it, with its tokens and all it may reach. Refused with 409 while a target or
    a query endpoint runs as it. Owners only."""
    await service.delete(project_id, account_id)
    say_if_waiting(response, service.applier)


@router.get("/{account_id}/users")
async def list_users(
    project_id: str, account_id: str, service: ServiceAccountServiceDep
) -> list[MemberRead]:
    """The members given use permission on it. The project's owners have it too, and are not
    listed unless it was given to them before."""
    return list(await service.list_users(project_id, account_id))


@router.put("/{account_id}/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def add_user(
    project_id: str, account_id: str, user_id: UUID, service: ServiceAccountServiceDep
) -> None:
    """Gives a member of the project, a person or a service account, use permission on it, until
    it is taken away or they leave the project. Owners only."""
    await service.add_user(project_id, account_id, user_id)


@router.delete("/{account_id}/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_user(
    project_id: str, account_id: str, user_id: UUID, service: ServiceAccountServiceDep
) -> None:
    """Takes use permission on it away from a member at once. Owners only."""
    await service.remove_user(project_id, account_id, user_id)


@router.get("/{account_id}/tokens")
async def list_tokens(
    project_id: str, account_id: str, service: ServiceAccountServiceDep
) -> list[TokenRead]:
    """Its tokens, revoked ones too. Owners only."""
    return [TokenRead.model_validate(t) for t in await service.list_tokens(project_id, account_id)]


@router.post("/{account_id}/tokens", status_code=status.HTTP_201_CREATED)
async def create_token(
    project_id: str, account_id: str, data: TokenCreate, service: ServiceAccountServiceDep
) -> TokenCreated:
    """Creates a token, shown only in this answer. Owners only."""
    return await service.create_token(project_id, account_id, data)


@router.delete("/{account_id}/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_token(
    project_id: str, account_id: str, token_id: UUID, service: ServiceAccountServiceDep
) -> None:
    """Revokes a token at once. Owners only."""
    await service.revoke_token(project_id, account_id, token_id)
