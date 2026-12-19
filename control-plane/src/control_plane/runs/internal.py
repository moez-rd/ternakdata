"""The orchestrator's API: the spec of a run it claimed.

Not for users: the orchestrator signs in with INTERNAL_TOKEN, a secret it shares with
the control plane. The spec holds the secrets a runner needs, so it is only given out for
a run that is running.
"""

import secrets
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from control_plane.db import SessionDep
from control_plane.deps import IssuerDep, ObjectStorageDep, RunEnvironmentDep, SecretBoxDep
from control_plane.runs.models import Run, RunStatus
from control_plane.settings import get_settings
from control_plane.targets.execution import Internet, RunCannotStart
from control_plane.targets.registry import build_spec

bearer = HTTPBearer(auto_error=False)


def check_internal_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> None:
    expected = get_settings().internal_token
    if expected is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "INTERNAL_TOKEN is not set: no orchestrator"
        )
    given = credentials.credentials if credentials is not None else ""
    if not secrets.compare_digest(given.encode(), expected.get_secret_value().encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not the orchestrator")


router = APIRouter(
    prefix="/internal/v1",
    tags=["internal"],
    include_in_schema=False,
    dependencies=[Depends(check_internal_token)],
)


class RunSpecRead(BaseModel):
    # The runner to start: `<runner>-runner` in the runner image.
    runner: str
    # How long the run's container may reach the internet.
    internet: Internet
    spec: dict[str, Any]


@router.post("/runs/{run_id}/spec")
async def get_run_spec(
    run_id: UUID,
    session: SessionDep,
    secret_box: SecretBoxDep,
    environment: RunEnvironmentDep,
    issuer: IssuerDep,
    object_storage: ObjectStorageDep,
) -> RunSpecRead:
    """The runner to start for the run, and the spec to give it. 422 when the run cannot
    start as its target is now, with why: the orchestrator fails the run with that."""
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Run {run_id} not found")
    if run.status != RunStatus.RUNNING:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run {run_id} is not running")
    try:
        built = await build_spec(session, run, secret_box, environment, issuer, object_storage)
    except RunCannotStart as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    return RunSpecRead(runner=built.runner, internet=built.internet, spec=built.spec)
