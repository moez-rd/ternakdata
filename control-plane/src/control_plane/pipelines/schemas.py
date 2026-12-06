from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from control_plane.pipelines.models import Pipeline, RunStatus
from control_plane.projects.schemas import DisplayName, Slug

# A plain SQL identifier, as the runner accepts it for schemas, tables and columns.
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=63)]
# Catalog slugs use underscores, project-style slugs hyphens: take either, check in the service.
Reference = Annotated[str, Field(min_length=1, max_length=40)]


class PipelineTable(BaseModel):
    """One table to copy, into a table of the same name in the pipeline's namespace."""

    model_config = ConfigDict(extra="forbid")

    name: Identifier
    mode: Literal["replace", "append", "merge"] = Field(
        description="replace: copy the whole table each run. append: add rows; with a "
        "cursor, only rows past the last run's cursor. merge: upsert rows past the cursor "
        "by primary key"
    )
    primary_key: list[Identifier] = []
    cursor: Identifier | None = Field(
        default=None, description="A column that grows when a row is added or changed"
    )

    @model_validator(mode="after")
    def _check_mode(self) -> Self:
        # The same rules as the runner's: a pipeline that saves runs.
        if self.mode == "merge" and not self.primary_key:
            raise ValueError(f"table {self.name}: merge needs a primary_key")
        if self.mode == "merge" and self.cursor is None:
            raise ValueError(f"table {self.name}: merge needs a cursor")
        if self.mode == "replace" and self.cursor is not None:
            raise ValueError(f"table {self.name}: replace copies everything, so it takes no cursor")
        return self


Tables = Annotated[list[PipelineTable], Field(min_length=1, max_length=100)]


def _unique(tables: list[PipelineTable] | None) -> None:
    names = [table.name for table in tables or []]
    if len(names) != len(set(names)):
        raise ValueError("each table may be listed once")


class PipelineCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: Slug
    display_name: DisplayName
    connection: Reference = Field(description="Slug of a connection of the project")
    source_schema: Identifier = "public"
    catalog: Reference = Field(description="Slug of a catalog of the project, to write to")
    namespace: Identifier = Field(description="Created on the first run if it does not exist")
    tables: Tables

    @model_validator(mode="after")
    def _check_tables(self) -> Self:
        _unique(self.tables)
        return self


class PipelineUpdate(BaseModel):
    """Only what is given changes. A new namespace or catalog starts over: the first run
    there copies everything again."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    connection: Reference | None = None
    source_schema: Identifier | None = None
    catalog: Reference | None = None
    namespace: Identifier | None = None
    tables: Tables | None = None

    @model_validator(mode="after")
    def _check_tables(self) -> Self:
        _unique(self.tables)
        return self


class PipelineRead(BaseModel):
    id: UUID
    slug: str
    display_name: str
    connection: str
    source_schema: str
    catalog: str
    namespace: str
    tables: list[PipelineTable]
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, pipeline: Pipeline) -> Self:
        return cls(
            id=pipeline.id,
            slug=pipeline.slug,
            display_name=pipeline.display_name,
            connection=pipeline.connection.slug,
            source_schema=pipeline.source_schema,
            catalog=pipeline.catalog.slug,
            namespace=pipeline.namespace,
            tables=[PipelineTable.model_validate(table) for table in pipeline.tables],
            created_at=pipeline.created_at,
            updated_at=pipeline.updated_at,
        )


class TableRowsRead(BaseModel):
    name: str
    rows: int = Field(description="Rows written: all for replace, new or changed otherwise")


class RunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: RunStatus
    tables: list[TableRowsRead] | None = Field(description="Set once the run succeeded")
    error: str | None = Field(description="Why the run failed")
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
