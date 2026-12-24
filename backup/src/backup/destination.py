"""Where backups are kept: a folder of the host, or S3 storage (s3.py). Holds one restic
repository, encrypted with the recovery password."""

import os
import tempfile
from abc import ABC, abstractmethod
from typing import ClassVar

from backup.restic import WRONG_PASSWORD, Restic, ResticError
from backup.settings import DESTINATION, WORK, BackupError

# The name of the last destination that was used.
LAST_USED = WORK / "destination"


class Destination(ABC):
    # For messages: as .env names it.
    name: str
    # The setting that names a folder, and what it may be set to for a new start.
    new_start: ClassVar[str]
    # Why it may be empty although it held backups, and what to do.
    if_emptied: ClassVar[str]

    @abstractmethod
    def look(self) -> tuple[Restic, bool]:
        """The repository that is or would be here, and whether the destination is empty.
        Raises when it cannot be reached or used."""

    @abstractmethod
    def check_writable(self) -> None:
        """Raises when nothing can be stored here."""

    def repository(self) -> Restic | None:
        """The backups kept here, or None when the destination is new."""
        restic, new = self._find()
        return None if new else restic

    def open(self) -> Restic:
        """The backups kept here, ready for one more. Makes the repository in a new
        destination."""
        restic, new = self._find()
        self.check_writable()
        if new:
            restic.init()
        LAST_USED.write_text(self.name, encoding="utf-8")
        return restic

    def _find(self) -> tuple[Restic, bool]:
        """The repository, and whether it is still to be made. Refuses a destination that holds
        anything else, or that may be the wrong one."""
        restic, empty = self.look()
        if not empty:
            try:
                if restic.exists():
                    return restic, False
            except ResticError as error:
                if error.code != WRONG_PASSWORD:
                    raise BackupError(
                        f"The backups in {self.name} cannot be opened: {error}"
                    ) from error
                raise BackupError(
                    f"The backups in {self.name} were made with another recovery password. "
                    "Nothing was changed. Set BACKUP_RECOVERY_PASSWORD in .env to that password, "
                    f"or {self.new_start}."
                ) from error
            raise BackupError(
                f"{self.name} holds other files, and no backups. In .env, set {self.new_start}."
            )
        if LAST_USED.is_file() and LAST_USED.read_text(encoding="utf-8") == self.name:
            raise BackupError(
                f"{self.name} is empty, but held backups before. {self.if_emptied} To start "
                f"again, set {self.new_start} in .env."
            )
        return restic, True


class Folder(Destination):
    new_start = "BACKUP_FOLDER to another, empty folder"
    # Docker makes a folder that is missing, and a disk that is not attached leaves its folder
    # empty: a new start there would put the backups on the server's own disk.
    if_emptied = "If it is on another disk, attach it."

    def __init__(self, name: str) -> None:
        # In the container it is DESTINATION.
        self.name = name

    def look(self) -> tuple[Restic, bool]:
        if not DESTINATION.is_dir():
            raise BackupError(f"{self.name} is not a folder. Set BACKUP_FOLDER in .env to one.")
        return Restic(str(DESTINATION)), not any(DESTINATION.iterdir())

    def check_writable(self) -> None:
        try:
            tempfile.TemporaryFile(dir=DESTINATION).close()
        except OSError as error:
            raise BackupError(
                f"{self.name} cannot be written to: {os.strerror(error.errno or 0)}"
            ) from error
