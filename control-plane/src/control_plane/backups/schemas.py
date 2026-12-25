from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from control_plane.backups.models import BackupCause, BackupKind, BackupStatus, CheckReads
from control_plane.users.schemas import PersonRef


class CheckRequest(BaseModel):
    """What the check reads."""

    model_config = ConfigDict(extra="forbid")

    reads: CheckReads = Field(
        default=CheckReads.STRUCTURE,
        description="structure: every file that a backup needs is there, in its size. all: also "
        "reads all data again, which some providers charge for",
    )


class BackupItemRead(BaseModel):
    """A backup or a check: asked for, running, or how it went."""

    id: UUID
    kind: BackupKind
    reads: CheckReads | None = Field(description="What a check reads. Unset for a backup")
    status: BackupStatus = Field(description="queued: the backup service takes it in seconds")
    cause: BackupCause | None = Field(
        description="person: asked for in the console or the API. command: on the server. Unset "
        "when only the backup itself is known, as after a restore"
    )
    asked_by: PersonRef | None = Field(description="Who asked. Unset when nobody is known")
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    size: int | None = Field(description="What a restore of the backup brings back, in bytes")
    step: str | None = Field(
        description='What it does now, such as "Copying the files again (2 of 3)". Unset unless it '
        "runs, and until it is known"
    )
    error: str | None = Field(description="Why it failed. Of a check, also the damage it found")
    warning: str | None = Field(
        description="What went wrong after the backup was made: its check, or the removal of old "
        "ones. The backup counts"
    )
    tries: int = Field(
        description="Of a failed backup of the schedule: how many tries failed one after another. "
        "They are one item, with the times of the first and the error of the last"
    )
    last_try_at: datetime | None = Field(description="When the last of several tries started")
    removed: bool = Field(description="The backup is no longer at the destination")
    other_installation: bool = Field(
        description="Another installation made it, such as the server that this one was restored "
        "from. It says nothing about the state of this one's backups"
    )


class BackupState(StrEnum):
    OFF = "off"
    WAITING = "waiting"
    FINE = "fine"
    RUNNING = "running"
    FAILED = "failed"
    LATE = "late"
    NOT_RUNNING = "not_running"


class BackupProblem(StrEnum):
    FAILED = "failed"
    LATE = "late"
    NOT_RUNNING = "not_running"


class S3Destination(BaseModel):
    kind: Literal["s3"]
    endpoint: str
    bucket: str
    folder: str = Field(description="Empty: the whole bucket")


class FolderDestination(BaseModel):
    kind: Literal["folder"]
    path: str


class LastCheck(BaseModel):
    """The last check that came to an end, also one that belongs to a backup."""

    finished_at: datetime
    reads: Literal["structure", "part", "all"]
    part: int | None = Field(description="Which part of the data it read, for part")
    parts: int | None


class Damage(BaseModel):
    """Damage in the backups. It stands until a check of all data finds none."""

    found_at: datetime = Field(description="When it was found first")
    found: str


class BackupsRead(BaseModel):
    state: BackupState = Field(
        description="off: no destination is set. waiting: for the first backup. fine: the last "
        "one succeeded. running: a backup or a check runs. The others are the problem"
    )
    problem: BackupProblem | None = Field(
        description="What is wrong, also while a new try runs. failed: the last backup, or the "
        "settings in .env are wrong. late: none succeeded for twice the time between two. "
        "not_running: the backup service"
    )
    reason: str | None = Field(description="Why, for failed and late, when it is known")
    off_since: datetime | None = Field(description="Set while backups are off")
    destination: (
        Annotated[S3Destination | FolderDestination, Field(discriminator="kind")] | None
    ) = Field(description="Where backups go. Never with a key. Unset when off or not known")
    schedule: str | None = Field(
        description="A cron pattern. Like the three below, unset while .env is wrong"
    )
    timezone: str | None
    keep_daily: int | None = Field(description="Of how many days the newest backup is kept")
    keep_weekly: int | None = Field(description="Of how many weeks the newest backup is kept")
    next_at: datetime | None = Field(
        description="When the next backup of the schedule is made, or tried again. Unset while "
        "the service is not running"
    )
    last_check: LastCheck | None
    damage: Damage | None
    service_seen_at: datetime | None = Field(
        description="When the backup service was last seen. Unset: never"
    )
    items: list[BackupItemRead] = Field(description="The latest 100, the newest first")
