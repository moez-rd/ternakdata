from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from control_plane.runs.models import RunStatus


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


class RunRead(BaseModel):
    """A run of a pipeline or of a transformation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: RunStatus
    tables: list[TableRowsRead] | None = Field(
        description="A pipeline's run: rows written per table, once it succeeded"
    )
    commit_sha: str | None = Field(description="A transformation's run: the commit it used")
    nodes: list[NodeResultRead] | None = Field(
        description="A transformation's run: how each dbt node went"
    )
    error: str | None = Field(description="Why the run failed")
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
