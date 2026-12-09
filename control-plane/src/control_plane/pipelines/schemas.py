from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from control_plane.pipelines.models import Pipeline
from control_plane.projects.schemas import DisplayName, Slug
from control_plane.sources.types import (
    MODE_DESCRIPTION,
    PARENT_FIELD,
    PLACEHOLDER,
    AutoPaginator,
    CursorPaginator,
    HeaderLinkPaginator,
    Identifier,
    JsonLinkPaginator,
    JsonPath,
    Mode,
    OffsetPaginator,
    PageNumberPaginator,
    Paginator,
    QueryName,
    RestCursor,
    RestResource,
    SinglePagePaginator,
    UrlPath,
)

__all__ = [
    "AutoPaginator",
    "CursorPaginator",
    "HeaderLinkPaginator",
    "Identifier",
    "JsonLinkPaginator",
    "JsonPath",
    "MODE_DESCRIPTION",
    "Mode",
    "OffsetPaginator",
    "PARENT_FIELD",
    "PLACEHOLDER",
    "PageNumberPaginator",
    "Paginator",
    "PipelineCreate",
    "PipelineRead",
    "PipelineSource",
    "PipelineTable",
    "PipelineUpdate",
    "PostgresPipelineSource",
    "QueryName",
    "Reference",
    "RestApiPipelineSource",
    "RestCursor",
    "RestResource",
    "SinglePagePaginator",
    "UrlPath",
]

# Catalog slugs use underscores, project-style slugs hyphens: take either, check in the service.
Reference = Annotated[str, Field(min_length=1, max_length=40)]


class PipelineTable(BaseModel):
    """One PostgreSQL table to copy, into a table of the same name in the pipeline's namespace."""

    model_config = ConfigDict(extra="forbid")

    name: Identifier
    mode: Mode = Field(description=MODE_DESCRIPTION)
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


class PostgresPipelineSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["postgres"] = "postgres"
    db_schema: Identifier = Field(default="public", description="The PostgreSQL schema")
    tables: Annotated[list[PipelineTable], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def _check(self) -> Self:
        _unique([table.name for table in self.tables], "table")
        return self


class RestApiPipelineSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["rest_api"] = "rest_api"
    resources: Annotated[list[RestResource], Field(min_length=1, max_length=50)]

    @model_validator(mode="after")
    def _check(self) -> Self:
        _unique([resource.name for resource in self.resources], "resource")
        by_name = {resource.name: resource for resource in self.resources}
        for resource in self.resources:
            if resource.parent is None:
                continue
            parent = by_name.get(resource.parent[0])
            if parent is None or parent is resource:
                raise ValueError(
                    f"resource {resource.name}: its path names {resource.parent[0]}, which is "
                    "not another resource of the pipeline"
                )
            if parent.parent is not None:
                raise ValueError(
                    f"resource {resource.name}: its parent {parent.name} is a child resource "
                    "itself; one level only"
                )
        return self


PipelineSource = Annotated[
    PostgresPipelineSource | RestApiPipelineSource, Field(discriminator="kind")
]


def _unique(names: list[str], noun: str) -> None:
    if len(names) != len(set(names)):
        raise ValueError(f"each {noun} may be listed once")


class PipelineCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: Slug
    display_name: DisplayName
    connection: Reference = Field(description="Slug of a connection of the project")
    source: PipelineSource = Field(description="What to read, of the connection's kind")
    catalog: Reference = Field(description="Slug of a catalog of the project, to write to")
    namespace: Identifier = Field(description="Created on the first run if it does not exist")


class PipelineUpdate(BaseModel):
    """Only what is given changes. A new namespace or catalog starts over: the first run
    there copies everything again. A connection of another kind needs a new source."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    connection: Reference | None = None
    source: PipelineSource | None = None
    catalog: Reference | None = None
    namespace: Identifier | None = None


_PIPELINE_SOURCE: TypeAdapter[PipelineSource] = TypeAdapter(PipelineSource)


class PipelineRead(BaseModel):
    id: UUID
    slug: str
    display_name: str
    connection: str
    source: PipelineSource
    catalog: str
    namespace: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, pipeline: Pipeline) -> Self:
        return cls(
            id=pipeline.id,
            slug=pipeline.slug,
            display_name=pipeline.display_name,
            connection=pipeline.connection.slug,
            source=_PIPELINE_SOURCE.validate_python(pipeline.source),
            catalog=pipeline.catalog.slug,
            namespace=pipeline.namespace,
            created_at=pipeline.created_at,
            updated_at=pipeline.updated_at,
        )
