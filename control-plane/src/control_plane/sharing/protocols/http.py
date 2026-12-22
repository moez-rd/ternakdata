"""HTTP: a query endpoint is a GET URL, answering JSON or CSV."""

import csv
import io
import json
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response

from control_plane.ports import JsonValue, QueryResult
from control_plane.queries.schemas import MAX_ROWS, QueryResultRead
from control_plane.sharing.objects.query_endpoint import RESERVED_NAMES
from control_plane.sharing.protocols.base import Protocol

# Says, on a CSV answer, whether rows were left out (max_rows, or limit).
TRUNCATED_HEADER = "X-Result-Truncated"


def _router() -> APIRouter:
    from control_plane.deps import SharingServiceDep

    router = APIRouter(tags=["sharing"])

    @router.get(
        "/projects/{project_id}/shares/{share_id}/endpoints/{endpoint_id}/data",
        response_model=QueryResultRead,
        responses={200: {"content": {"text/csv": {}}}},
    )
    async def call_endpoint(
        project_id: str,
        share_id: str,
        endpoint_id: str,
        request: Request,
        service: SharingServiceDep,
        format: Literal["json", "csv"] = "json",
        limit: Annotated[
            int | None, Query(ge=1, le=MAX_ROWS, description="At most this many rows")
        ] = None,
    ) -> Response | QueryResultRead:
        """Runs the endpoint's query and returns its rows. Give each of its parameters in the
        query string, by name: ?customer_id=42&since=2026-01-01. A CSV answer has a header
        row, and says in X-Result-Truncated whether rows were left out. For the project's
        members and the share's consumers, when the share enables HTTP."""
        values = [(k, v) for k, v in request.query_params.multi_items() if k not in RESERVED_NAMES]
        result = await service.call(
            project_id, share_id, endpoint_id, values, limit, protocol="http"
        )
        if format == "csv":
            return Response(
                _csv(result),
                media_type="text/csv; charset=utf-8",
                headers={
                    TRUNCATED_HEADER: "true" if result.truncated else "false",
                    "Content-Disposition": f'inline; filename="{endpoint_id}.csv"',
                },
            )
        return QueryResultRead.model_validate(result)

    return router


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
