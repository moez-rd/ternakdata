"""Where runs keep their output, as they reach the control plane:

PUT /run-outputs/v1/output

The body is the output (the executed notebook), signed in with the run token of the
transformation's own catalog. Members read it at GET /projects/{project_id}/runs/{id}/output.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from control_plane.db import SessionDep
from control_plane.deps import RuntimeDep
from control_plane.errors import TooLargeError
from control_plane.runs.outputs import MAX_OUTPUT, keep_output
from control_plane.runs.tokens import TokenRefused

bearer = HTTPBearer(auto_error=False)
router = APIRouter(prefix="/run-outputs", tags=["run outputs"], include_in_schema=False)


@router.put("/v1/output", status_code=204)
async def put_output(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    session: SessionDep,
    runtime: RuntimeDep,
) -> Response:
    if credentials is None:
        return _unauthorized("Sign in with a run's token")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_OUTPUT:
            raise TooLargeError(f"A run keeps at most {MAX_OUTPUT // 2**20} MB of output")
    try:
        await keep_output(
            session, runtime.issuer, runtime.run_outputs, credentials.credentials, bytes(body)
        )
    except TokenRefused as exc:
        return _unauthorized(str(exc))
    return Response(status_code=204)


def _unauthorized(message: str) -> Response:
    return JSONResponse({"detail": message}, 401, headers={"WWW-Authenticate": "Bearer"})
