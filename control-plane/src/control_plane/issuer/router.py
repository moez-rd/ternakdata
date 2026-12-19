"""The issuer's discovery and public key endpoints. Open, as OAuth requires."""

from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from control_plane.deps import IssuerDep

router = APIRouter(include_in_schema=False)


@router.get("/.well-known/openid-configuration")
async def discovery(issuer: IssuerDep) -> dict[str, Any]:
    return issuer.discovery()


@router.get("/.well-known/jwks.json")
async def jwks(issuer: IssuerDep) -> JSONResponse:
    return JSONResponse(issuer.jwks(), headers={"Cache-Control": "public, max-age=300"})
