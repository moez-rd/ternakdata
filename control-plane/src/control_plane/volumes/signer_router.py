"""The volume signer's endpoints, for runs and Spark: Iceberg's S3 remote signer, and where
a volume's files are, at

POST /volume-signer/v1/aws/s3/sign
GET  /volume-signer/v1/volumes/{catalog}/{namespace}/{volume}

A client takes `http://control-plane:8000/volume-signer` as its signer URI. It signs in
with the token it uses for the catalog server, a run's or a query session's, and is
answered as Iceberg's signer answers: `{"uri", "headers"}`, or an error
`{"error": {"message", "type", "code"}}`.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Path
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from control_plane.db import SessionDep
from control_plane.deps import RuntimeDep
from control_plane.runs.tokens import TokenRefused
from control_plane.volumes.paths import NAME
from control_plane.volumes.signer import (
    MAX_DELETE_KEYS,
    S3Request,
    SignInvalid,
    SignRefused,
    VolumeUnknown,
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


class VolumeLocationRead(BaseModel):
    """Where a volume's files are: keys under `prefix` in `bucket`, at `endpoint`."""

    bucket: str
    prefix: str
    endpoint: str
    region: str


Name = Annotated[str, Path(pattern=NAME.pattern, max_length=63)]


@router.post("/v1/aws/s3/sign")
async def sign(
    given: S3SignRequest,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    session: SessionDep,
    runtime: RuntimeDep,
) -> JSONResponse:
    """The headers of an S3 request on a volume of the run token's catalog."""
    if credentials is None:
        return _unauthorized()
    request = S3Request(
        method=given.method,
        uri=given.uri,
        headers=given.headers,
        body=given.body,
    )
    try:
        headers = await runtime.volume_signer.sign(session, credentials.credentials, request)
    except TokenRefused as exc:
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


@router.get("/v1/volumes/{catalog}/{namespace}/{volume}")
async def locate(
    catalog: Name,
    namespace: Name,
    volume: Name,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    session: SessionDep,
    runtime: RuntimeDep,
) -> JSONResponse:
    """Where the files of a volume of the token's catalog are, to sign requests for them."""
    if credentials is None:
        return _unauthorized()
    try:
        location = await runtime.volume_signer.locate(
            session, credentials.credentials, catalog, namespace, volume
        )
    except TokenRefused as exc:
        return _error(401, "NotAuthorizedException", str(exc))
    except SignRefused as exc:
        return _error(403, "ForbiddenException", str(exc))
    except VolumeUnknown as exc:
        return _error(404, "NoSuchVolumeException", str(exc))
    return JSONResponse(VolumeLocationRead(**vars(location)).model_dump())


def _unauthorized() -> JSONResponse:
    return _error(401, "NotAuthorizedException", "Sign in with a run's or a query session's token")


def _error(code: int, kind: str, message: str) -> JSONResponse:
    """An error as Iceberg's REST specification shapes it."""
    headers = {"WWW-Authenticate": "Bearer"} if code == 401 else None
    return JSONResponse(
        {"error": {"message": message, "type": kind, "code": code}}, code, headers=headers
    )
