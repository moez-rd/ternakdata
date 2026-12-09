import logging
from typing import Literal

import httpx
from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.db import SessionDep
from control_plane.deps import LakekeeperHttpDep

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


class HealthRead(BaseModel):
    status: Literal["ok", "error"]
    checks: dict[str, str]


async def check_database(session: AsyncSession) -> str:
    try:
        await session.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError) as exc:
        logger.warning("database healthcheck failed", exc_info=exc)
        return f"error: {type(exc).__name__}"

    return "ok"


async def check_lakekeeper(client: httpx.AsyncClient | None) -> str:
    if client is None:
        return "ok"
    try:
        (await client.get("/health")).raise_for_status()
    except httpx.HTTPError as exc:
        logger.warning("lakekeeper healthcheck failed", exc_info=exc)
        return f"error: {type(exc).__name__}"

    return "ok"


@router.get("/health")
async def health(
    response: Response,
    session: SessionDep,
    lakekeeper: LakekeeperHttpDep,
) -> HealthRead:
    checks = {
        "database": await check_database(session),
        "lakekeeper": await check_lakekeeper(lakekeeper),
    }

    healthy = all(result == "ok" for result in checks.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthRead(status="ok" if healthy else "error", checks=checks)
