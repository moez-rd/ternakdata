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
    CollectionCreate,
    CollectionRead,
    CollectionUpdate,
    ConsumerAdd,
    ConsumerRead,
    ProtocolRead,
    SharedCollectionRead,
)

router = APIRouter(prefix="/projects/{project_id}", tags=["sharing"])
shared_router = APIRouter(tags=["sharing"])


@shared_router.get("/collections")
async def list_shared_with_me(service: SharingServiceDep) -> list[SharedCollectionRead]:
    """The collections given to you, as a consumer, with their endpoints. Call one over HTTP
    with GET /api/v1/projects/{project}/endpoints/{endpoint}/data."""
    return list(await service.shared())


@shared_router.get("/sharing-protocols")
async def list_protocols() -> list[ProtocolRead]:
    """Every protocol a collection may enable."""
    return [
        ProtocolRead(
            kind=p.kind, title=p.title, description=p.description, objects=sorted(p.objects)
        )
        for p in PROTOCOLS.values()
    ]


# --- Query endpoints --------------------------------------------------------------------


@router.get("/endpoints")
async def list_endpoints(project_id: str, service: SharingServiceDep) -> list[EndpointRead]:
    return await service.list_endpoints(project_id)


@router.post("/endpoints", status_code=status.HTTP_201_CREATED)
async def create_endpoint(
    project_id: str, data: EndpointCreate, service: SharingServiceDep
) -> EndpointRead:
    """Creates a query endpoint. Until a collection holds it, only the project's members may
    call it."""
    return await service.create_endpoint(project_id, data)


@router.get("/endpoints/{endpoint_id}")
async def get_endpoint(
    project_id: str, endpoint_id: str, service: SharingServiceDep
) -> EndpointRead:
    return await service.get_endpoint(project_id, endpoint_id)


@router.patch("/endpoints/{endpoint_id}")
async def update_endpoint(
    project_id: str, endpoint_id: str, data: EndpointUpdate, service: SharingServiceDep
) -> EndpointRead:
    """Changes the endpoint, in every collection that holds it."""
    return await service.update_endpoint(project_id, endpoint_id, data)


@router.delete("/endpoints/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_endpoint(project_id: str, endpoint_id: str, service: SharingServiceDep) -> None:
    """Deletes the endpoint, which takes it out of its collections."""
    await service.delete_endpoint(project_id, endpoint_id)


# --- Collections ------------------------------------------------------------------------


@router.get("/collections")
async def list_collections(project_id: str, service: SharingServiceDep) -> list[CollectionRead]:
    return [CollectionRead.model_validate(c) for c in await service.list_collections(project_id)]


@router.post("/collections", status_code=status.HTTP_201_CREATED)
async def create_collection(
    project_id: str, data: CollectionCreate, service: SharingServiceDep
) -> CollectionRead:
    return CollectionRead.model_validate(await service.create_collection(project_id, data))


@router.get("/collections/{collection_id}")
async def get_collection(
    project_id: str, collection_id: str, service: SharingServiceDep
) -> CollectionRead:
    return CollectionRead.model_validate(await service.get_collection(project_id, collection_id))


@router.patch("/collections/{collection_id}")
async def update_collection(
    project_id: str, collection_id: str, data: CollectionUpdate, service: SharingServiceDep
) -> CollectionRead:
    collection = await service.update_collection(project_id, collection_id, data)
    return CollectionRead.model_validate(collection)


@router.delete("/collections/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_collection(
    project_id: str, collection_id: str, service: SharingServiceDep
) -> None:
    """Deletes the collection. Its endpoints stay in the project."""
    await service.delete_collection(project_id, collection_id)


@router.get("/collections/{collection_id}/endpoints")
async def list_collection_endpoints(
    project_id: str, collection_id: str, service: SharingServiceDep
) -> list[EndpointRead]:
    return await service.list_collection_endpoints(project_id, collection_id)


@router.put(
    "/collections/{collection_id}/endpoints/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def add_to_collection(
    project_id: str, collection_id: str, endpoint_id: str, service: SharingServiceDep
) -> None:
    """Puts an endpoint of the project in the collection, so its consumers may call it."""
    await service.add_to_collection(project_id, collection_id, endpoint_id)


@router.delete(
    "/collections/{collection_id}/endpoints/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def remove_from_collection(
    project_id: str, collection_id: str, endpoint_id: str, service: SharingServiceDep
) -> None:
    """Takes the endpoint out of the collection. It stays in the project."""
    await service.remove_from_collection(project_id, collection_id, endpoint_id)


# --- Consumers --------------------------------------------------------------------------


@router.get("/collections/{collection_id}/consumers")
async def list_consumers(
    project_id: str, collection_id: str, service: SharingServiceDep
) -> list[ConsumerRead]:
    """Who may call the collection's endpoints besides the project's members."""
    return list(await service.list_consumers(project_id, collection_id))


@router.post("/collections/{collection_id}/consumers", status_code=status.HTTP_201_CREATED)
async def add_consumer(
    project_id: str, collection_id: str, data: ConsumerAdd, service: SharingServiceDep
) -> ConsumerRead:
    """Gives the collection to a person (by email) or a service account of any project (by
    its id). Owners only. A person not registered yet is registered by this."""
    return await service.add_consumer(project_id, collection_id, data)


@router.delete(
    "/collections/{collection_id}/consumers/{user_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def remove_consumer(
    project_id: str, collection_id: str, user_id: UUID, service: SharingServiceDep
) -> None:
    await service.remove_consumer(project_id, collection_id, user_id)
