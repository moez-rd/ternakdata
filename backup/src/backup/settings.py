"""What compose tells the service, and where the service finds things in its container.

restic and PostgreSQL's tools read their own variables, so no secret is ever an argument:
RESTIC_PASSWORD (the recovery password), AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY (the key
of the S3 storage), PGHOST, PGDATABASE, PGUSER and PGPASSWORD."""

import os
import re
from dataclasses import dataclass
from pathlib import Path

DOCS = "https://moez-rd.github.io/ternakdata/backup"

# RustFS's data volume. Read-only, but for a restore.
RUSTFS = Path("/rustfs")
# PostgreSQL's data volume, which only a restore gets.
POSTGRES = Path("/postgres")
# The install folder, with .env and the compose files, read-only.
INSTALL = Path("/install")
# BACKUP_FOLDER.
DESTINATION = Path("/destination")
# The service's own volume: its lock, the time of the next backup, restic's cache and what a
# backup copies before storing it.
WORK = Path("/var/lib/backup")


class BackupError(Exception):
    """Why a command stopped, in words for the person who ran it."""


@dataclass(frozen=True)
class S3Settings:
    # As .env has them. Each may be empty.
    endpoint: str
    bucket: str
    folder: str
    access_key: str
    secret_key: str


@dataclass(frozen=True)
class DestinationSettings:
    # As .env names it: a folder of the host, or S3 storage. Backups are off when neither is
    # set.
    folder: str
    s3: S3Settings

    @classmethod
    def from_environment(cls) -> DestinationSettings:
        return cls(
            folder=os.environ.get("BACKUP_FOLDER", ""),
            s3=S3Settings(
                endpoint=os.environ.get("BACKUP_S3_ENDPOINT", ""),
                bucket=os.environ.get("BACKUP_S3_BUCKET", ""),
                folder=os.environ.get("BACKUP_S3_FOLDER", ""),
                access_key=os.environ.get("AWS_ACCESS_KEY_ID", ""),
                secret_key=os.environ.get("AWS_SECRET_ACCESS_KEY", ""),
            ),
        )

    def without_secrets(self, message: str) -> str:
        """What the storage says may hold the key it was given."""
        passwords = (os.environ.get(name) for name in ("RESTIC_PASSWORD", "PGPASSWORD"))
        for secret in filter(None, [self.s3.access_key, self.s3.secret_key, *passwords]):
            message = re.sub(rf"(?<![\w-]){re.escape(secret)}(?![\w-])", "***", message)
        return message


@dataclass(frozen=True)
class RoutineSettings:
    """When backups are made by themselves, and how many are kept. As .env has them."""

    schedule: str
    timezone: str
    keep_daily: str
    keep_weekly: str
    check_parts: str

    @classmethod
    def from_environment(cls) -> RoutineSettings:
        return cls(
            schedule=os.environ["BACKUP_SCHEDULE"],
            timezone=os.environ["BACKUP_TIMEZONE"],
            keep_daily=os.environ["BACKUP_KEEP_DAILY"],
            keep_weekly=os.environ["BACKUP_KEEP_WEEKLY"],
            check_parts=os.environ["BACKUP_CHECK_PARTS"],
        )


def whole_number(setting: str, value: str, least: int, most: int = 9999) -> int:
    if not re.fullmatch(r"[0-9]{1,4}", value) or not least <= int(value) <= most:
        raise BackupError(
            f"{setting} in .env must be a whole number from {least} to {most}, not {value}."
        )
    return int(value)


@dataclass(frozen=True)
class PlatformSettings:
    """What a backup must know of the platform it copies."""

    # As compose reads them. An empty compose_file means compose's default files.
    compose_file: str
    compose_path_separator: str
    # RustFS's image, whose tag is its version.
    rustfs_image: str
    # The Ternakdata version, from the image.
    version: str

    @classmethod
    def from_environment(cls) -> PlatformSettings:
        return cls(
            compose_file=os.environ.get("COMPOSE_FILE", ""),
            compose_path_separator=os.environ["COMPOSE_PATH_SEPARATOR"],
            rustfs_image=os.environ["RUSTFS_IMAGE"],
            version=os.environ["TERNAKDATA_VERSION"],
        )
