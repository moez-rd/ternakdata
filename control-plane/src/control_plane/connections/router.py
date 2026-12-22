from typing import Annotated

from fastapi import APIRouter, Query, status
from pydantic import TypeAdapter

from control_plane.connections.models import Connection
from control_plane.connections.schemas import (
    ConnectionCreate,
    ConnectionRead,
    ConnectionUpdate,
    SampleRead,
    SampleRequest,
    SourceObjectRead,
)
from control_plane.deps import ConnectionServiceDep

router = APIRouter(prefix="/projects/{project_id}/connections", tags=["connections"])

_read = TypeAdapter[ConnectionRead](ConnectionRead)


def _of(connection: Connection) -> ConnectionRead:
    return _read.validate_python(connection, from_attributes=True)


@router.get("")
async def list_connections(project_id: str, service: ConnectionServiceDep) -> list[ConnectionRead]:
    return [_of(c) for c in await service.list(project_id)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_connection(
    project_id: str, data: ConnectionCreate, service: ConnectionServiceDep
) -> ConnectionRead:
    return _of(await service.create(project_id, data))


@router.get("/{connection_id}")
async def get_connection(
    project_id: str, connection_id: str, service: ConnectionServiceDep
) -> ConnectionRead:
    return _of(await service.get(project_id, connection_id))


@router.patch("/{connection_id}")
async def update_connection(
    project_id: str, connection_id: str, data: ConnectionUpdate, service: ConnectionServiceDep
) -> ConnectionRead:
    return _of(await service.update(project_id, connection_id, data))


@router.delete("/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(
    project_id: str, connection_id: str, service: ConnectionServiceDep
) -> None:
    await service.delete(project_id, connection_id)


@router.post("/{connection_id}/test", status_code=status.HTTP_204_NO_CONTENT)
async def test_connection(
    project_id: str, connection_id: str, service: ConnectionServiceDep
) -> None:
    """Connects with the saved settings and secret, and signs in: for a REST API, calls its
    check path. 502 with the reason when that fails."""
    await service.test(project_id, connection_id)


@router.get("/{connection_id}/objects")
async def list_source_objects(
    project_id: str,
    connection_id: str,
    service: ConnectionServiceDep,
    scope: Annotated[
        str | None,
        Query(
            max_length=200,
            description="Where to list, as the source's scope field takes it, such as a "
            "PostgreSQL schema. Default: that field's default",
        ),
    ] = None,
) -> list[SourceObjectRead]:
    """The tables the connection may read, with their columns and primary keys. For kinds
    with the list_objects capability."""
    objects = await service.list_objects(project_id, connection_id, scope)
    return [SourceObjectRead.model_validate(o) for o in objects]


@router.post("/{connection_id}/sample")
async def sample_item(
    project_id: str, connection_id: str, data: SampleRequest, service: ConnectionServiceDep
) -> SampleRead:
    """The first page of an item, as an ingestion would read it, to try one before saving
    it. For kinds with the sample capability. Nothing is saved. 502 with the reason when the
    system fails."""
    sample = await service.sample(project_id, connection_id, data)
    return SampleRead(
        url=sample.url,
        data_selector=sample.data_selector,
        rows=[dict(row) for row in sample.rows],
        row_count=sample.row_count,
    )
