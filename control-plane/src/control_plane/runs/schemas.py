from datetime import datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from control_plane.runs.models import RunCause, RunStatus
from control_plane.targets.schemas import TargetRef
from ternakdata_connectors.types import Identifier

# A dbt node selector, as dbt's --select and --exclude take them: "fct_sales",
# "+fct_sales", "tag:nightly", "path:models/mart", "a,b" (both). Never starting with "-",
# which dbt would read as an option.
Selector = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z0-9_.:/+*@,=][A-Za-z0-9_.:/+*@,=-]*$", max_length=200)
]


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
        "every row again",
    )


class TransformationRunRequest(BaseModel):
    """What one run of a transformation does: a dbt command, on all nodes or a selection."""

    model_config = ConfigDict(extra="forbid")

    command: Literal["build", "run", "test"] = "build"
    select: list[Selector] = Field(default=[], max_length=50, description="dbt --select")
    exclude: list[Selector] = Field(default=[], max_length=50, description="dbt --exclude")
    full_refresh: bool = Field(
        default=False, description="Rebuild incremental models from scratch (build and run)"
    )

    @model_validator(mode="after")
    def _check_full_refresh(self) -> Self:
        if self.full_refresh and self.command == "test":
            raise ValueError("full_refresh does not apply to the test command")
        return self


class TableRowsRead(BaseModel):
    name: str
    rows: int = Field(description="Rows written: all for replace, new or changed otherwise")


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


class IngestionResultRead(BaseModel):
    """An ingestion's run, once it succeeded."""

    model_config = ConfigDict(extra="forbid")

    tables: list[TableRowsRead]


class TransformationResultRead(BaseModel):
    """A transformation's run, failed or not."""

    model_config = ConfigDict(extra="forbid")

    commit: str | None = Field(
        description="The commit it used, once the repository was checked out"
    )
    nodes: list[NodeResultRead] = Field(description="How each dbt node went")


class RunRead(BaseModel):
    """A run of a target (an ingestion or a transformation)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    target: TargetRef = Field(description="The target this run executes")
    status: RunStatus
    job_id: UUID | None = Field(description="The job it ran for. Unset: Run now on the target")
    cause: RunCause = Field(
        description="manual: Run now, of the target or of a job. schedule or after: a job's "
        "trigger. retry: a job's failed run, tried again"
    )
    cause_run_id: UUID | None = Field(
        description="after: the run that succeeded and started this one. retry: the attempt "
        "that failed"
    )
    attempt: int = Field(description="1, then 2 for the first retry, and so on")
    not_before: datetime | None = Field(description="A retry waits in the queue until then")
    parameters: dict[str, Any] = Field(
        description="What the run was asked to do: an IngestionRunRequest or a "
        "TransformationRunRequest"
    )
    result: IngestionResultRead | TransformationResultRead | None = Field(
        description="What the runner reported, by the target's family. Unset while the run "
        "goes on, and when it ended without one (cancelled, or the runner crashed)"
    )
    error: str | None = Field(description="Why the run failed")
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    cancel_requested_at: datetime | None = Field(
        description="When someone asked to stop the run while it was running"
    )


class RunLogRead(BaseModel):
    """A piece of what the runner wrote while the run went on."""

    model_config = ConfigDict(from_attributes=True)

    seq: int = Field(description="Its place in the run's log; ask for those after it next")
    text: str
    created_at: datetime
