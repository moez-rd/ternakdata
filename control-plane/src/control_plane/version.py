"""The Ternakdata version of the running control plane, for platform admins."""

from fastapi import APIRouter
from pydantic import BaseModel, Field

from control_plane.access import require_platform_admin
from control_plane.auth.deps import PrincipalDep
from control_plane.deps import RuntimeDep

router = APIRouter(tags=["version"])


class TernakdataVersionRead(BaseModel):
    version: str = Field(
        description="A published image: its tag in the registry, `sha-<commit>`. Built locally: "
        "`local-<commit>`, or `local` when the commit is not known"
    )


@router.get("/version")
async def get_version(principal: PrincipalDep, runtime: RuntimeDep) -> TernakdataVersionRead:
    """The version of Ternakdata that runs. Platform admins only."""
    require_platform_admin(principal, "see the version")
    return TernakdataVersionRead(version=runtime.version)
