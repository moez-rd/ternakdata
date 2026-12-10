from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from control_plane.deps import RunServiceDep
from control_plane.runs.schemas import RunLogRead, RunRead
from control_plane.targets.models import TargetKind

router = APIRouter(prefix="/projects/{project_slug}/runs", tags=["runs"])


@router.get("")
async def list_runs(
    project_slug: str,
    service: RunServiceDep,
    kind: TargetKind | None = None,
    target: Annotated[str | None, Query(max_length=40)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[RunRead]:
    """The latest runs in the project first, optionally filtered by target kind or slug."""
    runs = await service.list(project_slug, kind=kind, target_slug=target, limit=limit)
    return [RunRead.model_validate(run) for run in runs]


@router.get("/{run_id}")
async def get_run(project_slug: str, run_id: UUID, service: RunServiceDep) -> RunRead:
    return RunRead.model_validate(await service.get(project_slug, run_id))


@router.post("/{run_id}/cancel")
async def cancel_run(project_slug: str, run_id: UUID, service: RunServiceDep) -> RunRead:
    """Cancels a queued run at once. A running one is asked to stop: it ends as cancelled
    once the orchestrator has stopped it."""
    return RunRead.model_validate(await service.cancel(project_slug, run_id))


@router.get("/{run_id}/logs")
async def get_run_logs(
    project_slug: str,
    run_id: UUID,
    service: RunServiceDep,
    after: Annotated[int, Query(ge=0, description="Only the pieces after this seq")] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
) -> list[RunLogRead]:
    """What the runner wrote while the run went on, in pieces, in order. Ask again with
    the last seq as `after` for what came since."""
    logs = await service.logs(project_slug, run_id, after=after, limit=limit)
    return [RunLogRead.model_validate(log) for log in logs]
