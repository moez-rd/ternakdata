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

router = APIRouter(prefix="/projects/{project_slug}/connections", tags=["connections"])

_read = TypeAdapter[ConnectionRead](ConnectionRead)


def _of(connection: Connection) -> ConnectionRead:
    return _read.validate_python(connection, from_attributes=True)


@router.get("")
async def list_connections(
    project_slug: str, service: ConnectionServiceDep
) -> list[ConnectionRead]:
    return [_of(c) for c in await service.list(project_slug)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_connection(
    project_slug: str, data: ConnectionCreate, service: ConnectionServiceDep
) -> ConnectionRead:
    return _of(await service.create(project_slug, data))


@router.get("/{slug}")
async def get_connection(
    project_slug: str, slug: str, service: ConnectionServiceDep
) -> ConnectionRead:
    return _of(await service.get(project_slug, slug))


@router.patch("/{slug}")
async def update_connection(
    project_slug: str, slug: str, data: ConnectionUpdate, service: ConnectionServiceDep
) -> ConnectionRead:
    return _of(await service.update(project_slug, slug, data))


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(project_slug: str, slug: str, service: ConnectionServiceDep) -> None:
    await service.delete(project_slug, slug)


@router.post("/{slug}/test", status_code=status.HTTP_204_NO_CONTENT)
async def test_connection(project_slug: str, slug: str, service: ConnectionServiceDep) -> None:
    """Connects with the saved settings and secret, and signs in: for a REST API, calls its
    check path. 502 with the reason when that fails."""
    await service.test(project_slug, slug)


@router.get("/{slug}/objects")
async def list_source_objects(
    project_slug: str,
    slug: str,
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
    objects = await service.list_objects(project_slug, slug, scope)
    return [SourceObjectRead.model_validate(o) for o in objects]


@router.post("/{slug}/sample")
async def sample_item(
    project_slug: str, slug: str, data: SampleRequest, service: ConnectionServiceDep
) -> SampleRead:
    """The first page of an item, as an ingestion would read it, to try one before saving
    it. For kinds with the sample capability. Nothing is saved. 502 with the reason when the
    system fails."""
    sample = await service.sample(project_slug, slug, data)
    return SampleRead(
        url=sample.url,
        data_selector=sample.data_selector,
        rows=[dict(row) for row in sample.rows],
        row_count=sample.row_count,
    )
