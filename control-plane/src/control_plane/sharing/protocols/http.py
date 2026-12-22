"""HTTP: a query endpoint is a GET URL, answering JSON or CSV."""

import csv
import io
import json
from collections import Counter
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field

from control_plane.errors import ConflictError
from control_plane.ports import JsonValue, QueryResult
from control_plane.queries.schemas import MAX_ROWS, ResultColumnRead
from control_plane.sharing.objects.query_endpoint import RESERVED_NAMES
from control_plane.sharing.protocols.base import Protocol

# Says, on a CSV answer, whether rows were left out (max_rows, or limit).
TRUNCATED_HEADER = "X-Result-Truncated"


class EndpointResultRead(BaseModel):
    columns: list[ResultColumnRead] = Field(description="In the query's order")
    rows: list[dict[str, Any]] = Field(
        description="Values by column name. Decimals, dates and times are strings, "
        "binary values base64."
    )
    truncated: bool = Field(description="True when the query had more rows than were returned")


def _router() -> APIRouter:
    from control_plane.deps import SharingServiceDep

    router = APIRouter(tags=["sharing"])

    @router.get(
        "/projects/{project_id}/endpoints/{endpoint_id}/data",
        response_model=EndpointResultRead,
        responses={200: {"content": {"text/csv": {}}}},
    )
    async def call_endpoint(
        project_id: str,
        endpoint_id: str,
        request: Request,
        service: SharingServiceDep,
        format: Literal["json", "csv"] = "json",
        limit: Annotated[
            int | None, Query(ge=1, le=MAX_ROWS, description="At most this many rows")
        ] = None,
    ) -> Response | EndpointResultRead:
        """Runs the endpoint's query and returns its rows. Give each of its parameters in the
        query string, by name: ?customer_id=42&since=2026-01-01. A JSON answer has each row as
        an object, and is refused with 409 when two columns have the same name. A CSV answer
        has a header row, and says in X-Result-Truncated whether rows were left out. For the
        project's members, and the consumers of a collection that holds it and enables HTTP."""
        values = [(k, v) for k, v in request.query_params.multi_items() if k not in RESERVED_NAMES]
        result = await service.call(project_id, endpoint_id, values, limit, protocol="http")
        if format == "csv":
            return Response(
                _csv(result),
                media_type="text/csv; charset=utf-8",
                headers={
                    TRUNCATED_HEADER: "true" if result.truncated else "false",
                    "Content-Disposition": f'inline; filename="{endpoint_id}.csv"',
                },
            )
        return _objects(result)

    return router


def _objects(result: QueryResult) -> EndpointResultRead:
    """The result with each row as an object. Refused when two columns have the same name:
    an object would lose the value of one."""
    names = [column.name for column in result.columns]
    if repeated := [name for name, count in Counter(names).items() if count > 1]:
        raise ConflictError(
            f"The endpoint's query returns more than one column named {', '.join(repeated)}: "
            "give each its own name with an alias (AS)"
        )
    return EndpointResultRead(
        columns=[ResultColumnRead.model_validate(column) for column in result.columns],
        rows=[dict(zip(names, row, strict=True)) for row in result.rows],
        truncated=result.truncated,
    )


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


HTTP = Protocol(
    kind="http",
    title="HTTP",
    description="Each query endpoint is a GET URL that answers JSON or CSV. MCP's "
    "call_endpoint reads over it too",
    objects=frozenset({"query_endpoint"}),
    router=_router,
)
