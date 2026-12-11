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
    SchemaName,
    SourceTableRead,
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
    """Connects with the saved settings and secret: for a REST API, signs in and calls its
    check path. 502 with the reason when that fails."""
    await service.test(project_slug, slug)


@router.get("/{slug}/tables")
async def list_source_tables(
    project_slug: str,
    slug: str,
    service: ConnectionServiceDep,
    schema: Annotated[SchemaName, Query(description="The PostgreSQL schema")] = "public",
) -> list[SourceTableRead]:
    """The tables in the schema that the connection's user may read. PostgreSQL only."""
    tables = await service.list_tables(project_slug, slug, schema)
    return [SourceTableRead.model_validate(t) for t in tables]


@router.post("/{slug}/sample")
async def sample_resource(
    project_slug: str, slug: str, data: SampleRequest, service: ConnectionServiceDep
) -> SampleRead:
    """The first page of a REST API resource, as an ingestion would read it, to try one
    before saving it. Nothing is saved. 502 with the reason when the API fails."""
    sample = await service.sample(project_slug, slug, data)
    return SampleRead(
        url=sample.url,
        data_selector=sample.data_selector,
        rows=[dict(row) for row in sample.rows],
        row_count=sample.row_count,
    )
