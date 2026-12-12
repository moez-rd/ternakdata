"""The control plane's own health. Lakekeeper is left out: it starts after the control
plane is healthy, because it needs the issuer's keys."""

import logging
from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.db import SessionDep
from control_plane.deps import IssuerDep
from control_plane.issuer.keys import NoSigningKeyError
from control_plane.issuer.service import Issuer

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


def check_issuer(issuer: Issuer) -> str:
    try:
        issuer.keys.signing_key()
    except NoSigningKeyError:
        return "error: no signing key"
    return "ok"


@router.get("/health")
async def health(response: Response, session: SessionDep, issuer: IssuerDep) -> HealthRead:
    checks = {
        "database": await check_database(session),
        "issuer": check_issuer(issuer),
    }

    healthy = all(result == "ok" for result in checks.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthRead(status="ok" if healthy else "error", checks=checks)
