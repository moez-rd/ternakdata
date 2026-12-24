"""What compose tells the service, and where the service finds things in its container.

restic and PostgreSQL's tools read their own variables, so no secret is ever an argument:
RESTIC_PASSWORD (the recovery password), AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY (the key
of the S3 storage), PGHOST, PGUSER and PGPASSWORD."""

import os
from dataclasses import dataclass
from pathlib import Path

DOCS = "https://moez-rd.github.io/ternakdata/backup"

# RustFS's data volume, read-only.
RUSTFS = Path("/rustfs")
# The install folder, with .env and the compose files, read-only.
INSTALL = Path("/install")
# BACKUP_FOLDER.
DESTINATION = Path("/destination")
# The service's own volume: its lock, restic's cache and what a backup copies before storing it.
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
class Settings:
    # The destination as .env names it: a folder of the host, or S3 storage. Backups are off
    # when neither is set.
    folder: str
    s3: S3Settings
    # As compose reads them. An empty compose_file means compose's default files.
    compose_file: str
    compose_path_separator: str
    # RustFS's image, whose tag is its version.
    rustfs_image: str
    # The Ternakdata version, from the image.
    version: str

    @classmethod
    def from_environment(cls) -> Settings:
        return cls(
            folder=os.environ.get("BACKUP_FOLDER", ""),
            s3=S3Settings(
                endpoint=os.environ.get("BACKUP_S3_ENDPOINT", ""),
                bucket=os.environ.get("BACKUP_S3_BUCKET", ""),
                folder=os.environ.get("BACKUP_S3_FOLDER", ""),
                access_key=os.environ.get("AWS_ACCESS_KEY_ID", ""),
                secret_key=os.environ.get("AWS_SECRET_ACCESS_KEY", ""),
            ),
            compose_file=os.environ.get("COMPOSE_FILE", ""),
            compose_path_separator=os.environ["COMPOSE_PATH_SEPARATOR"],
            rustfs_image=os.environ["RUSTFS_IMAGE"],
            version=os.environ["TERNAKDATA_VERSION"],
        )
