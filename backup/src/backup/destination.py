"""Where backups are kept: a folder of the host. Holds one restic repository, encrypted with
the recovery password."""

import os
import tempfile
from dataclasses import dataclass

from backup.restic import WRONG_PASSWORD, Restic, ResticError
from backup.settings import DESTINATION, WORK, BackupError

# The name of the last destination that was used.
LAST_USED = WORK / "destination"


@dataclass(frozen=True)
class Folder:
    # As .env names it, for messages: in the container it is DESTINATION.
    name: str

    def repository(self) -> Restic | None:
        """The backups kept here, or None when the folder is new. Refuses a folder that holds
        anything else, or that may be the wrong one."""
        if not DESTINATION.is_dir():
            raise BackupError(f"{self.name} is not a folder. Set BACKUP_FOLDER in .env to one.")
        restic = Restic(str(DESTINATION))
        try:
            if restic.exists():
                return restic
        except ResticError as error:
            if error.code != WRONG_PASSWORD:
                raise BackupError(
                    f"The backups in {self.name} cannot be opened: {error}"
                ) from error
            raise BackupError(
                f"The backups in {self.name} were made with another recovery password. Nothing "
                "was changed. Set BACKUP_RECOVERY_PASSWORD in .env to that password, or "
                "BACKUP_FOLDER to an empty folder."
            ) from error
        if any(DESTINATION.iterdir()):
            raise BackupError(
                f"{self.name} holds other files, and no backups. Set BACKUP_FOLDER in .env to an "
                "empty folder."
            )
        # Docker makes a folder that is missing, and a disk that is not attached leaves its
        # folder empty: a new start there would put the backups on the server's own disk.
        if LAST_USED.is_file() and LAST_USED.read_text(encoding="utf-8") == self.name:
            raise BackupError(
                f"{self.name} is empty, but held backups before. If it is on another disk, attach "
                "it. To start again, set BACKUP_FOLDER in .env to another folder."
            )
        return None

    def open(self) -> Restic:
        """The backups kept here, ready for one more. Makes the repository in a new folder."""
        restic = self.repository()
        try:
            tempfile.TemporaryFile(dir=DESTINATION).close()
        except OSError as error:
            raise BackupError(
                f"{self.name} cannot be written to: {os.strerror(error.errno or 0)}"
            ) from error
        if restic is None:
            restic = Restic(str(DESTINATION))
            restic.init()
        LAST_USED.write_text(self.name, encoding="utf-8")
        return restic
