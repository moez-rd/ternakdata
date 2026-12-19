"""What an ingestion reads from a volume: files of a volume of its project, each set loaded
into a table. Not a connector: it needs no connection, and the dlt runner reads the files
through the control plane's volume signer."""

from typing import Annotated, ClassVar, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ternakdata_connectors.base import Capability, Source
from ternakdata_connectors.types import (
    GLOB_DESCRIPTION,
    Folder,
    Glob,
    Identifier,
    Mode,
    matches,
    unique,
)

# The kind of an ingestion's source that reads a volume, beside the connectors' kinds.
KIND = "volume"
TITLE = "Volume"
# merge upserts by primary key. Every run reads only the files new or changed since the last,
# which needs no cursor: incremental is not a capability it offers.
CAPABILITIES: frozenset[Capability] = frozenset({"merge"})

Format = Literal["csv", "jsonl", "json", "parquet"]


class VolumeTable(BaseModel):
    """A set of files of the volume, loaded into the table of its name."""

    model_config = ConfigDict(extra="forbid")

    name: Identifier = Field(title="Table")
    path: Folder = Field(
        default="", title="Folder", description="The folder in the volume. Empty: all of it"
    )
    glob: Glob = Field(default="**", description=GLOB_DESCRIPTION.format(below="the folder"))
    format: Format = Field(
        default="csv",
        description="csv: with a header row. jsonl: one JSON object per line. json: an array "
        "of objects, or one object. parquet",
    )
    mode: Mode = Field(
        default="append",
        description="append: add the rows of the files new or changed since the last run. "
        "merge: the same, upserted by primary key. replace: read every file each run",
    )
    primary_key: list[Identifier] = Field(default=[], title="Primary key")

    @model_validator(mode="after")
    def _check_mode(self) -> Self:
        if self.mode == "merge" and not self.primary_key:
            raise ValueError(f"table {self.name}: merge needs a primary_key")
        return self

    def matches(self, relative_path: str) -> bool:
        """Whether the file at `relative_path`, below the folder, is one of these files."""
        return matches(self.glob, relative_path)

    @property
    def key_prefix(self) -> str:
        """The folder as paths in the volume start with it: the folder and a slash, or ""."""
        return f"{self.path}/" if self.path else ""


class VolumeSource(Source):
    """Sets of files of one volume. The volume itself is the ingestion's, not the source's."""

    items_field: ClassVar[str] = "tables"

    tables: Annotated[list[VolumeTable], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def _check(self) -> Self:
        unique(self.table_names, "table")
        return self
