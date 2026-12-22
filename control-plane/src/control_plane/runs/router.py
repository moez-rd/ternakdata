import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from control_plane.deps import RunServiceDep
from control_plane.runs.outputs import NOTEBOOK_TYPE
from control_plane.runs.schemas import RunLogRead, RunRead
from control_plane.targets.models import TargetKind

router = APIRouter(prefix="/projects/{project_id}/runs", tags=["runs"])


@router.get("")
async def list_runs(
    project_id: str,
    service: RunServiceDep,
    kind: TargetKind | None = None,
    target_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[RunRead]:
    """The latest runs in the project first, optionally filtered by target kind or id."""
    runs = await service.list(project_id, kind=kind, target_id=target_id, limit=limit)
    usable = await service.usable_accounts(project_id)
    return [RunRead.of(run, usable) for run in runs]


@router.get("/{run_id}")
async def get_run(project_id: str, run_id: UUID, service: RunServiceDep) -> RunRead:
    run = await service.get(project_id, run_id)
    return RunRead.of(run, await service.usable_accounts(project_id))


@router.post("/{run_id}/cancel")
async def cancel_run(project_id: str, run_id: UUID, service: RunServiceDep) -> RunRead:
    """Cancels a queued run at once. A running one is asked to stop: it ends as cancelled
    once the orchestrator has stopped it."""
    run = await service.cancel(project_id, run_id)
    return RunRead.of(run, await service.usable_accounts(project_id))


@router.get(
    "/{run_id}/output",
    response_class=Response,
    responses={
        200: {
            "description": "The executed notebook (nbformat 4), with its outputs",
            "content": {NOTEBOOK_TYPE: {"schema": {"type": "object"}}},
        },
        403: {"description": "You may not use the account the run ran as"},
        404: {"description": "The run kept no output"},
    },
)
async def get_run_output(project_id: str, run_id: UUID, service: RunServiceDep) -> Response:
    """What a run of a notebook kept: the executed notebook, up to the cell that failed if
    one did. Its HTML and JavaScript outputs are the code's: show them only in a sandboxed
    frame."""
    run, target, body = await service.output(project_id, run_id)
    file_name = f"{_file_name(target.display_name)}-{str(run.id)[-8:]}.ipynb"
    return Response(
        body,
        media_type=NOTEBOOK_TYPE,
        headers={
            # Opened on its own, it is a file to save, never a page of the console's origin.
            "Content-Disposition": f'attachment; filename="{file_name}"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
            "Cache-Control": "private, no-cache",
        },
    )


def _file_name(name: str) -> str:
    """The name with only what is safe in a header and on any disk."""
    return re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-") or "notebook"


@router.get(
    "/{run_id}/logs",
    responses={403: {"description": "You may not use the account the run runs as"}},
)
async def get_run_logs(
    project_id: str,
    run_id: UUID,
    service: RunServiceDep,
    after: Annotated[int, Query(ge=0, description="Only the pieces after this seq")] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
) -> list[RunLogRead]:
    """What the runner wrote while the run went on, in pieces, in order. Ask again with
    the last seq as `after` for what came since."""
    logs = await service.logs(project_id, run_id, after=after, limit=limit)
    return [RunLogRead.model_validate(log) for log in logs]
