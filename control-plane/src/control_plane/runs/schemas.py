import logging
from datetime import datetime
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from control_plane.access import UsableAccounts
from control_plane.ids import ShortId, short_id
from control_plane.runs.details import details_visible
from control_plane.runs.models import Run, RunCause, RunStatus
from control_plane.scripts.parameters import ScriptParameter
from control_plane.targets.schemas import TargetRead
from control_plane.users.schemas import RunAsRead
from ternakdata_connectors.types import Identifier


class IngestionRunRequest(BaseModel):
    """What one run of an ingestion does."""

    model_config = ConfigDict(extra="forbid")

    tables: list[Identifier] | None = Field(
        default=None,
        min_length=1,
        description="Copy only these of the ingestion's tables. Unset: all of them",
    )
    full_refresh: bool = Field(
        default=False,
        description="Start the tables over: empty them, forget their cursors and copy "
        "every row again. For files: copy every file again, up to date or not",
    )


class TableRowsRead(BaseModel):
    name: str
    rows: int = Field(description="Rows written: all for replace, new or changed otherwise")


class FilesCopiedRead(BaseModel):
    """How one item's files went, for an ingestion into a volume."""

    name: str = Field(description="The item, and the folder its files went into")
    copied: int = Field(description="Files new or changed since the last run, copied now")
    skipped: int = Field(description="Files whose copy is up to date")
    failed: int = Field(description="Files that could not be copied; the next run tries again")


class NodeResultRead(BaseModel):
    """How one dbt node of a transformation's run went."""

    name: str
    kind: str = Field(description="model, test, seed or snapshot")
    status: Literal["success", "warn", "error", "skipped"]
    seconds: float
    message: str | None = Field(description="Why it failed, warned or was skipped")
    relation: str | None = Field(
        description="The table or view a model wrote, as catalog.namespace.name"
    )


logger = logging.getLogger(__name__)


class IngestionResultRead(BaseModel):
    """An ingestion's run into tables, once it succeeded."""

    tables: list[TableRowsRead]


class FilesResultRead(BaseModel):
    """An ingestion's run into a volume, failed or not: it fails when any file did."""

    files: list[FilesCopiedRead]


class TransformationResultRead(BaseModel):
    """A run of a transformation or a script, failed or not."""

    commit: str | None = Field(
        description="The commit it used, once the repository was checked out"
    )
    nodes: list[NodeResultRead] = Field(
        default=[], description="How each dbt node went; empty for another kind"
    )


RunResultRead = IngestionResultRead | FilesResultRead | TransformationResultRead
_RUN_RESULT: TypeAdapter[RunResultRead] = TypeAdapter(RunResultRead)


def result_of(value: Any) -> RunResultRead | None:
    """A run's result, as the runner reported it and the orchestrator stored it, without
    looking. None when it is none of the families': one odd result never breaks a list of
    runs. Fields a runner adds are left out."""
    if value is None:
        return None
    try:
        return _RUN_RESULT.validate_python(value)
    except ValidationError as error:
        logger.warning("a run result of unknown shape is left out: %s", error)
        return None


class RunStarter(BaseModel):
    """Who asked for a run: a person, or a service account by its name."""

    model_config = ConfigDict(from_attributes=True)

    display_name: str | None = Field(description="A person's name, from their IdP")
    email: str | None = Field(description="A person's email; unset for a service account")
    name: str | None = Field(description="A service account's name; unset for a person")


class RunRead(BaseModel):
    """A run of a target: an ingestion, a transformation or a script, which names its job."""

    id: UUID
    target: TargetRead = Field(description="The target this run executes")
    status: RunStatus
    job_id: ShortId | None = Field(description="The job it ran for. Unset: Run now on the target")
    cause: RunCause = Field(
        description="manual: Run now, of the target or of a job. schedule or after: a job's "
        "trigger. retry: a job's failed run, tried again"
    )
    cause_run_id: UUID | None = Field(
        description="after: the run that succeeded and started this one. retry: the attempt "
        "that failed"
    )
    started_by: RunStarter | None = Field(
        description="Who asked for it with Run now, of the target or of a job. Unset for a "
        "job's trigger or retry"
    )
    run_as: RunAsRead | None = Field(
        description="The service account it runs as: its target's when the run started, kept "
        "when the target changes. Unset until then, and once the account is deleted"
    )
    attempt: int = Field(description="1, then 2 for the first retry, and so on")
    not_before: datetime | None = Field(description="A retry waits in the queue until then")
    details_visible: bool = Field(
        description="Whether you see its details, which can hold data: `parameters`, `result`, "
        "`error`, its log and its output. False without use permission on the account it runs "
        "as: they are empty then, whatever happened, but for an `error` that only names a missing "
        "grant. Once that account is deleted, only owners "
        "see them"
    )
    parameters: list[ScriptParameter] | dict[str, Any] = Field(
        description="What the run was asked to do: an IngestionRunRequest, the run request of "
        "the transformation's kind (DbtRunRequest, PythonRunRequest), or the list of a script's "
        "parameters with the values of this run"
    )
    code_version: int | None = Field(
        description="The version of its code the run ran, for a target whose code "
        "is published from a workspace. Set when the run starts"
    )
    commit: str | None = Field(
        description="The commit the run used, for a target whose code is from Git. Set when the "
        "run ends; null when it failed before the repository was checked out"
    )
    main_file: str | None = Field(
        description="The Python file or notebook the run ran, as a path in its target's code, "
        "whatever the target runs now. A run of a notebook (`.ipynb`) keeps an output. Set when "
        "the run starts; null for a run of anything else"
    )
    result: RunResultRead | None = Field(
        description="What the runner reported, by the target's family. Unset while the run "
        "goes on, when it ended without one (cancelled, or the runner crashed), and when it "
        "is of no shape the API knows"
    )
    error: str | None = Field(description="Why the run failed")
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    cancel_requested_at: datetime | None = Field(
        description="When someone asked to stop the run while it was running"
    )

    @classmethod
    def of(cls, run: Run, usable: UsableAccounts) -> Self:
        """The run as a caller sees it who may use the accounts in `usable`."""
        visible = details_visible(run, usable)
        result = result_of(run.result)
        return cls(
            id=run.id,
            target=TargetRead.of(run.target),
            status=run.status,
            job_id=short_id(run.job_id) if run.job_id is not None else None,
            cause=run.cause,
            cause_run_id=run.cause_run_id,
            started_by=RunStarter.model_validate(run.started_by) if run.started_by else None,
            run_as=RunAsRead.model_validate(run.run_as) if run.run_as else None,
            attempt=run.attempt,
            not_before=run.not_before,
            details_visible=visible,
            parameters=run.parameters if visible else type(run.parameters)(),
            code_version=run.code_version,
            commit=result.commit if isinstance(result, TransformationResultRead) else None,
            main_file=run.main_file,
            result=result if visible else None,
            error=run.error if visible else run.missing_grant,
            created_at=run.created_at,
            started_at=run.started_at,
            finished_at=run.finished_at,
            cancel_requested_at=run.cancel_requested_at,
        )


class RunLogRead(BaseModel):
    """A piece of what the runner wrote while the run went on."""

    model_config = ConfigDict(from_attributes=True)

    seq: int = Field(description="Its place in the run's log; ask for those after it next")
    text: str
    created_at: datetime
