from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from control_plane.access import UsableAccounts
from control_plane.ids import ShortId, short_id
from control_plane.jobs.cron import check_cron, check_timezone
from control_plane.jobs.models import Job, JobTrigger, TriggerKind
from control_plane.projects.schemas import DisplayName
from control_plane.scripts.models import Script
from control_plane.scripts.parameters import ParameterName, ScriptParameter, ScriptParameters, Value
from control_plane.scripts.schemas import ScriptCreate, ScriptRead, ScriptUpdate
from control_plane.targets.schemas import TargetRead, TargetRef

Cron = Annotated[str, Field(max_length=100), AfterValidator(check_cron)]
Timezone = Annotated[str, Field(max_length=64), AfterValidator(check_timezone)]
Retries = Annotated[int, Field(ge=0, le=10)]
RetryDelay = Annotated[int, Field(ge=0, le=86400)]
PARAMETERS = (
    "What each run does: an IngestionRunRequest for an ingestion, the run request of its kind "
    "(DbtRunRequest, PythonRunRequest) for a transformation. Unset: what Run now does"
)
SCRIPT_PARAMETERS = "For a script: its parameters, a list of name, type and value"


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
    """A job runs either a target or a script of its own. Creating a job with a script from a
    workspace also publishes the script's folder, as version 1; when that is refused, no job is
    made."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName
    target: TargetRef | None = Field(
        default=None, description="The ingestion or transformation this job runs"
    )
    script: ScriptCreate | None = Field(
        default=None, description="The Python file or notebook this job runs"
    )
    parameters: ScriptParameters | dict[str, Any] = Field(
        default={}, description=f"{PARAMETERS}. {SCRIPT_PARAMETERS}"
    )
    retries: Retries = Field(default=0, description="How many times a failed run is tried again")
    retry_delay_seconds: RetryDelay = Field(
        default=60, description="How long after a failed run it is tried again"
    )
    enabled: bool = True
    triggers: Triggers = []

    @model_validator(mode="after")
    def _check_what_runs(self) -> Self:
        if (self.target is None) == (self.script is None):
            raise ValueError("A job runs either a target or a script: give one of them")
        if self.script is None and isinstance(self.parameters, list):
            raise ValueError("Only the parameters of a script are a list")
        if self.script is not None and isinstance(self.parameters, dict):
            if self.parameters:
                raise ValueError("The parameters of a script are a list of name, type and value")
            self.parameters = []
        return self


class JobUpdate(BaseModel):
    """Only what is given changes. The target is fixed: make another job to run another
    one. `triggers` replaces the job's triggers; a schedule left as it was keeps its next
    time. `parameters` count for the runs queued from now on."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    script: ScriptUpdate | None = Field(
        default=None, description="What changes of the job's script; only for a job that has one"
    )
    parameters: ScriptParameters | dict[str, Any] | None = Field(
        default=None, description=f"{PARAMETERS}. {SCRIPT_PARAMETERS}"
    )
    retries: Retries | None = None
    retry_delay_seconds: RetryDelay | None = None
    enabled: bool | None = Field(
        default=None, description="Disabling a job also cancels its runs that still wait"
    )
    triggers: Triggers | None = None


class JobRunRequest(BaseModel):
    """What one run of a job does otherwise than the job says."""

    model_config = ConfigDict(extra="forbid")

    parameters: dict[ParameterName, Value] = Field(
        default={},
        max_length=20,
        description="Other values for parameters of the job's script, by name, as in "
        '{"day": "2026-12-31"}; the others keep the job\'s. They need use permission on its '
        "run-as account. A job without a script takes none",
    )


class TriggerRead(BaseModel):
    kind: TriggerKind
    cron: str | None
    timezone: str | None
    next_run_at: datetime | None = Field(
        description="A schedule: when it fires next. Unset until the orchestrator has worked "
        "it out, and while the job is disabled"
    )
    target: TargetRead | None = Field(description="After: the target whose runs start the job")

    @classmethod
    def of(cls, trigger: JobTrigger, *, enabled: bool) -> Self:
        return cls(
            kind=trigger.kind,
            cron=trigger.cron,
            timezone=trigger.timezone,
            next_run_at=trigger.next_run_at if enabled else None,
            target=TargetRead.of(trigger.after_target) if trigger.after_target else None,
        )


class JobRead(BaseModel):
    id: ShortId
    display_name: str
    target: TargetRead = Field(
        description="What it runs. A script has the id and the name of its job"
    )
    script: ScriptRead | None = Field(description="The script it runs; null for another target")
    parameters: list[ScriptParameter] | dict[str, Any] = Field(
        description=f"What each run does, as the target's run request says. {SCRIPT_PARAMETERS}"
    )
    retries: int
    retry_delay_seconds: int
    enabled: bool
    triggers: list[TriggerRead]
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, job: Job, usable: UsableAccounts) -> Self:
        """The job as a caller sees it who may use the accounts in `usable`."""
        return cls(
            id=short_id(job.id),
            display_name=job.display_name,
            target=TargetRead.of(job.target),
            script=ScriptRead.of(job.target, usable) if isinstance(job.target, Script) else None,
            parameters=job.parameters,
            retries=job.retries,
            retry_delay_seconds=job.retry_delay_seconds,
            enabled=job.enabled,
            triggers=[TriggerRead.of(t, enabled=job.enabled) for t in job.triggers],
            created_at=job.created_at,
            updated_at=job.updated_at,
        )
