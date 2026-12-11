from uuid import UUID

from fastapi import APIRouter, status

from control_plane.deps import SharingServiceDep
from control_plane.sharing.objects.query_endpoint import (
    EndpointCreate,
    EndpointRead,
    EndpointUpdate,
)
from control_plane.sharing.protocols.registry import PROTOCOLS
from control_plane.sharing.schemas import (
    ConsumerAdd,
    ConsumerRead,
    ProtocolRead,
    ShareCreate,
    SharedShareRead,
    ShareRead,
    ShareUpdate,
)

router = APIRouter(prefix="/projects/{project_slug}/shares", tags=["sharing"])
shared_router = APIRouter(tags=["sharing"])


@shared_router.get("/shares")
async def list_shared_with_me(service: SharingServiceDep) -> list[SharedShareRead]:
    """The shares given to you, as a consumer, with their endpoints. Call one over HTTP
    with GET /api/v1/projects/{project}/shares/{share}/endpoints/{endpoint}/data."""
    return list(await service.shared())


@shared_router.get("/sharing-protocols")
async def list_protocols() -> list[ProtocolRead]:
    """Every protocol a share may enable."""
    return [
        ProtocolRead(
            kind=p.kind, title=p.title, description=p.description, objects=sorted(p.objects)
        )
        for p in PROTOCOLS.values()
    ]


# --- Shares -----------------------------------------------------------------------------


@router.get("")
async def list_shares(project_slug: str, service: SharingServiceDep) -> list[ShareRead]:
    return [ShareRead.model_validate(s) for s in await service.list_shares(project_slug)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_share(
    project_slug: str, data: ShareCreate, service: SharingServiceDep
) -> ShareRead:
    return ShareRead.model_validate(await service.create_share(project_slug, data))


@router.get("/{share_slug}")
async def get_share(project_slug: str, share_slug: str, service: SharingServiceDep) -> ShareRead:
    return ShareRead.model_validate(await service.get_share(project_slug, share_slug))


@router.patch("/{share_slug}")
async def update_share(
    project_slug: str, share_slug: str, data: ShareUpdate, service: SharingServiceDep
) -> ShareRead:
    return ShareRead.model_validate(await service.update_share(project_slug, share_slug, data))


@router.delete("/{share_slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_share(project_slug: str, share_slug: str, service: SharingServiceDep) -> None:
    """Deletes the share and its endpoints."""
    await service.delete_share(project_slug, share_slug)


# --- Consumers --------------------------------------------------------------------------


@router.get("/{share_slug}/consumers")
async def list_consumers(
    project_slug: str, share_slug: str, service: SharingServiceDep
) -> list[ConsumerRead]:
    """Who may read the share besides the project's members."""
    return list(await service.list_consumers(project_slug, share_slug))


@router.post("/{share_slug}/consumers", status_code=status.HTTP_201_CREATED)
async def add_consumer(
    project_slug: str, share_slug: str, data: ConsumerAdd, service: SharingServiceDep
) -> ConsumerRead:
    """Gives the share to a person (by email) or a service account (by subject). Owners
    only. Someone not registered yet is registered by this."""
    return await service.add_consumer(project_slug, share_slug, data)


@router.delete("/{share_slug}/consumers/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_consumer(
    project_slug: str, share_slug: str, user_id: UUID, service: SharingServiceDep
) -> None:
    await service.remove_consumer(project_slug, share_slug, user_id)


# --- Query endpoints --------------------------------------------------------------------


@router.get("/{share_slug}/endpoints")
async def list_endpoints(
    project_slug: str, share_slug: str, service: SharingServiceDep
) -> list[EndpointRead]:
    endpoints = await service.list_endpoints(project_slug, share_slug)
    return [EndpointRead.model_validate(e) for e in endpoints]


@router.post("/{share_slug}/endpoints", status_code=status.HTTP_201_CREATED)
async def create_endpoint(
    project_slug: str, share_slug: str, data: EndpointCreate, service: SharingServiceDep
) -> EndpointRead:
    endpoint = await service.create_endpoint(project_slug, share_slug, data)
    return EndpointRead.model_validate(endpoint)


@router.get("/{share_slug}/endpoints/{slug}")
async def get_endpoint(
    project_slug: str, share_slug: str, slug: str, service: SharingServiceDep
) -> EndpointRead:
    endpoint = await service.get_endpoint(project_slug, share_slug, slug)
    return EndpointRead.model_validate(endpoint)


@router.patch("/{share_slug}/endpoints/{slug}")
async def update_endpoint(
    project_slug: str,
    share_slug: str,
    slug: str,
    data: EndpointUpdate,
    service: SharingServiceDep,
) -> EndpointRead:
    endpoint = await service.update_endpoint(project_slug, share_slug, slug, data)
    return EndpointRead.model_validate(endpoint)


@router.delete("/{share_slug}/endpoints/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_endpoint(
    project_slug: str, share_slug: str, slug: str, service: SharingServiceDep
) -> None:
    await service.delete_endpoint(project_slug, share_slug, slug)
