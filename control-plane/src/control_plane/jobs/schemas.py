from datetime import datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from control_plane.jobs.cron import check_cron, check_timezone
from control_plane.jobs.models import Job, JobTrigger, TriggerKind
from control_plane.projects.schemas import DisplayName, Slug
from control_plane.targets.schemas import TargetRef

Cron = Annotated[str, Field(max_length=100), AfterValidator(check_cron)]
Timezone = Annotated[str, Field(max_length=64), AfterValidator(check_timezone)]
Retries = Annotated[int, Field(ge=0, le=10)]
RetryDelay = Annotated[int, Field(ge=0, le=86400)]
PARAMETERS = (
    "What each run does: an IngestionRunRequest for an ingestion, the run request of its kind "
    "(DbtRunRequest, PythonRunRequest) for a transformation. Unset: what Run now does"
)


class ScheduleTrigger(BaseModel):
    """Runs the job at the times a cron pattern gives. A time that passes while the job
    is disabled, or while the orchestrator is down, is skipped."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["schedule"]
    cron: Cron = Field(
        description="Minute, hour, day of month, month, day of week, as in '30 2 * * MON-FRI'; "
        "or @hourly, @daily, @weekly, @monthly, @yearly"
    )
    timezone: Timezone = Field(default="UTC", description="The time zone the pattern is read in")


class AfterTrigger(BaseModel):
    """Runs the job whenever a run of another target of the project succeeds: Run now, or
    one of a job."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["after"]
    target: TargetRef = Field(description="The target whose successful runs start this job")


Trigger = Annotated[ScheduleTrigger | AfterTrigger, Field(discriminator="kind")]
Triggers = Annotated[list[Trigger], Field(max_length=20)]


class JobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: Slug
    display_name: DisplayName
    target: TargetRef = Field(description="The target this job runs")
    parameters: dict[str, Any] = Field(default={}, description=PARAMETERS)
    retries: Retries = Field(default=0, description="How many times a failed run is tried again")
    retry_delay_seconds: RetryDelay = Field(
        default=60, description="How long after a failed run it is tried again"
    )
    enabled: bool = True
    triggers: Triggers = []


class JobUpdate(BaseModel):
    """Only what is given changes. The target is fixed: make another job to run another
    one. `triggers` replaces the job's triggers; a schedule left as it was keeps its next
    time."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    parameters: dict[str, Any] | None = Field(default=None, description=PARAMETERS)
    retries: Retries | None = None
    retry_delay_seconds: RetryDelay | None = None
    enabled: bool | None = Field(
        default=None, description="Disabling a job also cancels its runs that still wait"
    )
    triggers: Triggers | None = None


class TriggerRead(BaseModel):
    kind: TriggerKind
    cron: str | None
    timezone: str | None
    next_run_at: datetime | None = Field(
        description="A schedule: when it fires next. Unset until the orchestrator has worked "
        "it out, and while the job is disabled"
    )
    target: TargetRef | None = Field(description="After: the target whose runs start the job")

    @classmethod
    def of(cls, trigger: JobTrigger, *, enabled: bool) -> Self:
        return cls(
            kind=trigger.kind,
            cron=trigger.cron,
            timezone=trigger.timezone,
            next_run_at=trigger.next_run_at if enabled else None,
            target=TargetRef.of(trigger.after_target) if trigger.after_target else None,
        )


class JobRead(BaseModel):
    id: UUID
    slug: str
    display_name: str
    target: TargetRef
    parameters: dict[str, Any]
    retries: int
    retry_delay_seconds: int
    enabled: bool
    triggers: list[TriggerRead]
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, job: Job) -> Self:
        return cls(
            id=job.id,
            slug=job.slug,
            display_name=job.display_name,
            target=TargetRef.of(job.target),
            parameters=job.parameters,
            retries=job.retries,
            retry_delay_seconds=job.retry_delay_seconds,
            enabled=job.enabled,
            triggers=[TriggerRead.of(t, enabled=job.enabled) for t in job.triggers],
            created_at=job.created_at,
            updated_at=job.updated_at,
        )
