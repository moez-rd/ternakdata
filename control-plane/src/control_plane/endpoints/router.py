import csv
import io
import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response, status

from control_plane.deps import EndpointServiceDep
from control_plane.endpoints.schemas import (
    RESERVED_NAMES,
    ConsumerAdd,
    ConsumerRead,
    EndpointCreate,
    EndpointRead,
    EndpointUpdate,
    SharedEndpointRead,
)
from control_plane.ports import JsonValue, QueryResult
from control_plane.queries.schemas import MAX_ROWS, QueryResultRead

router = APIRouter(prefix="/projects/{project_slug}/endpoints", tags=["endpoints"])
shared_router = APIRouter(prefix="/endpoints", tags=["endpoints"])

# Says, on a CSV answer, whether rows were left out (max_rows, or limit).
TRUNCATED_HEADER = "X-Result-Truncated"


@shared_router.get("")
async def list_shared_endpoints(service: EndpointServiceDep) -> list[SharedEndpointRead]:
    """The endpoints shared with you, as a consumer: call them with GET
    /api/v1/projects/{project}/endpoints/{slug}/data."""
    return list(await service.shared())


@router.get("")
async def list_endpoints(project_slug: str, service: EndpointServiceDep) -> list[EndpointRead]:
    return [EndpointRead.model_validate(e) for e in await service.list(project_slug)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_endpoint(
    project_slug: str, data: EndpointCreate, service: EndpointServiceDep
) -> EndpointRead:
    return EndpointRead.model_validate(await service.create(project_slug, data))


@router.get("/{slug}")
async def get_endpoint(project_slug: str, slug: str, service: EndpointServiceDep) -> EndpointRead:
    return EndpointRead.model_validate(await service.get(project_slug, slug))


@router.patch("/{slug}")
async def update_endpoint(
    project_slug: str, slug: str, data: EndpointUpdate, service: EndpointServiceDep
) -> EndpointRead:
    return EndpointRead.model_validate(await service.update(project_slug, slug, data))


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_endpoint(project_slug: str, slug: str, service: EndpointServiceDep) -> None:
    await service.delete(project_slug, slug)


@router.get("/{slug}/consumers")
async def list_consumers(
    project_slug: str, slug: str, service: EndpointServiceDep
) -> list[ConsumerRead]:
    """Who may call the endpoint besides the project's members."""
    return list(await service.list_consumers(project_slug, slug))


@router.post("/{slug}/consumers", status_code=status.HTTP_201_CREATED)
async def add_consumer(
    project_slug: str, slug: str, data: ConsumerAdd, service: EndpointServiceDep
) -> ConsumerRead:
    """Lets a person (by email) or a service account (by subject) call the endpoint. Owners
    only. Someone not registered yet is registered by this."""
    return await service.add_consumer(project_slug, slug, data)


@router.delete("/{slug}/consumers/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_consumer(
    project_slug: str, slug: str, user_id: UUID, service: EndpointServiceDep
) -> None:
    await service.remove_consumer(project_slug, slug, user_id)


@router.get(
    "/{slug}/data",
    response_model=QueryResultRead,
    responses={200: {"content": {"text/csv": {}}}},
)
async def call_endpoint(
    project_slug: str,
    slug: str,
    request: Request,
    service: EndpointServiceDep,
    format: Literal["json", "csv"] = "json",
    limit: Annotated[
        int | None, Query(ge=1, le=MAX_ROWS, description="At most this many rows")
    ] = None,
) -> Response | QueryResultRead:
    """Runs the endpoint's query and returns its rows. Give each of its parameters in the
    query string, by name: ?customer_id=42&since=2026-01-01. A CSV answer has a header
    row, and says in X-Result-Truncated whether rows were left out."""
    values = [(k, v) for k, v in request.query_params.multi_items() if k not in RESERVED_NAMES]
    result = await service.call(project_slug, slug, values, limit)
    if format == "csv":
        return Response(
            _csv(result),
            media_type="text/csv; charset=utf-8",
            headers={
                TRUNCATED_HEADER: "true" if result.truncated else "false",
                "Content-Disposition": f'inline; filename="{slug}.csv"',
            },
        )
    return QueryResultRead.model_validate(result)


def _csv(result: QueryResult) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow([column.name for column in result.columns])
    writer.writerows([_cell(value) for value in row] for row in result.rows)
    return out.getvalue()


def _cell(value: JsonValue) -> str:
    match value:
        case None:
            return ""
        case bool():
            return "true" if value else "false"
        case list() | dict():
            return json.dumps(value, ensure_ascii=False)
        case _:
            return str(value)
