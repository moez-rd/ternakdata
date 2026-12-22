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


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_service_account(
    project_id: str, account_id: str, service: ServiceAccountServiceDep
) -> None:
    """Deletes it, with its tokens and all it may reach. Refused with 409 while an ingestion
    or a transformation runs as it. Owners only."""
    await service.delete(project_id, account_id)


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
