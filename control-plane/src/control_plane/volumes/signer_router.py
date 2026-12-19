"""The volume signer's endpoint, for runs: Iceberg's S3 remote signer, at

POST /volume-signer/v1/aws/s3/sign

A client takes `http://control-plane:8000/volume-signer` as its signer URI. It signs in
with a run token, the one it uses for the catalog server, and is answered as Iceberg's
signer answers: `{"uri", "headers"}`, or an error `{"error": {"message", "type", "code"}}`.
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from control_plane.db import SessionDep
from control_plane.deps import RuntimeDep
from control_plane.runs.tokens import RunTokenRefused
from control_plane.volumes.signer import (
    MAX_DELETE_KEYS,
    S3Request,
    SignInvalid,
    SignRefused,
)

# A DeleteObjects body of the most keys, each of the longest, fits.
MAX_BODY = MAX_DELETE_KEYS * 1200

bearer = HTTPBearer(auto_error=False)
router = APIRouter(prefix="/volume-signer", tags=["volume signer"], include_in_schema=False)


class S3SignRequest(BaseModel):
    """Iceberg's S3SignRequest. `region` and `properties` are taken and ignored: the
    signer signs for the object storage's region."""

    region: str | None = None
    uri: str = Field(max_length=4096)
    method: str = Field(max_length=10)
    headers: dict[str, list[str]] = Field(default_factory=dict, max_length=100)
    properties: dict[str, str] = Field(default_factory=dict)
    body: str | None = Field(default=None, max_length=MAX_BODY)


@router.post("/v1/aws/s3/sign")
async def sign(
    given: S3SignRequest,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    session: SessionDep,
    runtime: RuntimeDep,
) -> JSONResponse:
    """The headers of an S3 request on a volume of the run token's catalog."""
    if credentials is None:
        return _error(401, "NotAuthorizedException", "Sign in with a run token")
    request = S3Request(
        method=given.method,
        uri=given.uri,
        headers=given.headers,
        body=given.body,
    )
    try:
        headers = await runtime.volume_signer.sign(session, credentials.credentials, request)
    except RunTokenRefused as exc:
        return _error(401, "NotAuthorizedException", str(exc))
    except SignInvalid as exc:
        return _error(400, "BadRequestException", str(exc))
    except SignRefused as exc:
        return _error(403, "ForbiddenException", str(exc))
    # A signature is as good as a key until it expires: nothing may keep it.
    return JSONResponse(
        {"uri": given.uri, "headers": headers},
        headers={"Cache-Control": "no-store"},
    )


def _error(code: int, kind: str, message: str) -> JSONResponse:
    """An error as Iceberg's REST specification shapes it."""
    headers = {"WWW-Authenticate": "Bearer"} if code == 401 else None
    return JSONResponse(
        {"error": {"message": message, "type": kind, "code": code}}, code, headers=headers
    )
