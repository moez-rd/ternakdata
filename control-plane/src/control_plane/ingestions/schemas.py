from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from control_plane.ingestions.models import Ingestion
from control_plane.projects.schemas import DisplayName, Slug
from ternakdata_connectors.base import Source
from ternakdata_connectors.registry import variants
from ternakdata_connectors.types import Identifier

# Catalog slugs use underscores, project-style slugs hyphens: take either, check in the service.
Reference = Annotated[str, Field(min_length=1, max_length=40)]

if TYPE_CHECKING:

    class IngestionSource(Source):
        kind: str

else:
    # PostgresIngestionSource, RestApiIngestionSource, ...: the connector's Source, with its kind.
    IngestionSource = variants(lambda connector: connector.source, "IngestionSource")

_INGESTION_SOURCE: TypeAdapter[IngestionSource] = TypeAdapter(IngestionSource)


def source_of(ingestion: Ingestion) -> IngestionSource:
    """The ingestion's source, with the kind of its connection."""
    return _INGESTION_SOURCE.validate_python({"kind": ingestion.connection.kind} | ingestion.source)


def stored(source: IngestionSource) -> dict[str, Any]:
    """The source as ingestions.source keeps it: without the kind, which is its connection's."""
    return source.model_dump(exclude={"kind"})


class IngestionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: Slug
    display_name: DisplayName
    connection: Reference = Field(description="Slug of a connection of the project")
    source: IngestionSource = Field(description="What to read, of the connection's kind")
    catalog: Reference = Field(description="Slug of a catalog of the project, to write to")
    namespace: Identifier = Field(description="Created on the first run if it does not exist")


class IngestionUpdate(BaseModel):
    """Only what is given changes. A new namespace or catalog starts over: the first run
    there copies everything again. A connection of another kind needs a new source."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    connection: Reference | None = None
    source: IngestionSource | None = None
    catalog: Reference | None = None
    namespace: Identifier | None = None


class IngestionRead(BaseModel):
    id: UUID
    slug: str
    display_name: str
    connection: str
    source: IngestionSource
    tables: list[str] = Field(description="The tables it writes, one per item of its source")
    catalog: str
    namespace: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, ingestion: Ingestion) -> Self:
        source = source_of(ingestion)
        return cls(
            id=ingestion.id,
            slug=ingestion.slug,
            display_name=ingestion.display_name,
            connection=ingestion.connection.slug,
            source=source,
            tables=source.table_names,
            catalog=ingestion.catalog.slug,
            namespace=ingestion.namespace,
            created_at=ingestion.created_at,
            updated_at=ingestion.updated_at,
        )
