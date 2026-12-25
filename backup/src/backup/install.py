"""The files of the install folder that a restore needs: .env and the compose files."""

import shutil
from pathlib import Path, PurePosixPath

from backup.settings import INSTALL, BackupError, PlatformSettings


def copy(settings: PlatformSettings, target: Path) -> None:
    """Copies them into a new folder, at the same paths. Of a link, copies the file."""
    for name in [".env", *_compose_files(settings)]:
        # A path from Windows works here too.
        path = PurePosixPath(name.replace("\\", "/"))
        source = INSTALL / path
        if path.is_absolute() or ".." in path.parts or not source.is_file():
            raise BackupError(
                f"{name} is not a file of the install folder, so a backup cannot hold it."
                + ("" if name == ".env" else " COMPOSE_FILE names it.")
            )
        (target / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target / path)


def _compose_files(settings: PlatformSettings) -> list[str]:
    if settings.compose_file:
        return settings.compose_file.split(settings.compose_path_separator)
    # Without COMPOSE_FILE, compose reads an override too when there is one.
    overrides = ["compose.override.yaml", "compose.override.yml"]
    return ["compose.yaml", *(name for name in overrides if (INSTALL / name).is_file())]
