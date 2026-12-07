from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select

from control_plane.db import SessionDep
from control_plane.orchestrators.models import SEEN_WITHIN, Orchestrator

router = APIRouter(prefix="/orchestrators", tags=["orchestrators"])


class OrchestratorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    worker_id: str
    max_concurrent_runs: int
    started_at: datetime
    seen_at: datetime


@router.get("")
async def list_orchestrators(session: SessionDep) -> list[OrchestratorRead]:
    """The orchestrators running now. None: queued runs wait, and no job fires, until one
    starts."""
    found = await session.scalars(
        select(Orchestrator)
        .where(Orchestrator.seen_at > func.now() - SEEN_WITHIN)
        .order_by(Orchestrator.started_at)
    )
    return [OrchestratorRead.model_validate(o) for o in found]
