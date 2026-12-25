from fastapi import APIRouter, status

from control_plane.backups.schemas import BackupItemRead, BackupsRead, CheckRequest
from control_plane.deps import BackupServiceDep

router = APIRouter(prefix="/backups", tags=["backups"])


@router.get("")
async def read_backups(service: BackupServiceDep) -> BackupsRead:
    """How backups go, and the latest backups and checks. Platform admins only."""
    return await service.read()


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def start_backup(service: BackupServiceDep) -> BackupItemRead:
    """Asks the backup service for a backup now. Refused while a backup or a check waits or
    runs, and while none can be made. Platform admins only."""
    return await service.back_up()


@router.post("/checks", status_code=status.HTTP_202_ACCEPTED)
async def start_check(data: CheckRequest, service: BackupServiceDep) -> BackupItemRead:
    """Asks the backup service to look for damage in the backups now. Refused as a backup is.
    Platform admins only."""
    return await service.check(data.reads)
