from uuid import UUID

from fastapi import APIRouter, status

from control_plane.deps import ServiceAccountServiceDep
from control_plane.service_accounts.schemas import (
    ServiceAccountCreate,
    ServiceAccountDetail,
    ServiceAccountRead,
    ServiceAccountUpdate,
    TokenCreate,
    TokenCreated,
    TokenRead,
)

router = APIRouter(prefix="/service-accounts", tags=["service accounts"])


@router.get("")
async def list_service_accounts(service: ServiceAccountServiceDep) -> list[ServiceAccountRead]:
    return [ServiceAccountRead.model_validate(a) for a in await service.list()]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_service_account(
    data: ServiceAccountCreate, service: ServiceAccountServiceDep
) -> ServiceAccountRead:
    return ServiceAccountRead.model_validate(await service.create(data))


@router.get("/{account_id}")
async def get_service_account(
    account_id: UUID, service: ServiceAccountServiceDep
) -> ServiceAccountDetail:
    return await service.get(account_id)


@router.patch("/{account_id}")
async def update_service_account(
    account_id: UUID, data: ServiceAccountUpdate, service: ServiceAccountServiceDep
) -> ServiceAccountRead:
    return ServiceAccountRead.model_validate(await service.update(account_id, data))


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_service_account(account_id: UUID, service: ServiceAccountServiceDep) -> None:
    await service.delete(account_id)


@router.get("/{account_id}/tokens")
async def list_tokens(account_id: UUID, service: ServiceAccountServiceDep) -> list[TokenRead]:
    return [TokenRead.model_validate(t) for t in await service.list_tokens(account_id)]


@router.post("/{account_id}/tokens", status_code=status.HTTP_201_CREATED)
async def create_token(
    account_id: UUID, data: TokenCreate, service: ServiceAccountServiceDep
) -> TokenCreated:
    return await service.create_token(account_id, data)


@router.delete("/{account_id}/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_token(account_id: UUID, token_id: UUID, service: ServiceAccountServiceDep) -> None:
    await service.revoke_token(account_id, token_id)
