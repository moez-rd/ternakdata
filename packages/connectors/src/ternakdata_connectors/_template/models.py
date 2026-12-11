from typing import Annotated, ClassVar, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ternakdata_connectors.base import Settings, Source
from ternakdata_connectors.types import MODE_DESCRIPTION, Identifier, unique


class ExampleSettings(Settings):
    """How to reach the system. The console builds its form from this model's JSON Schema, so
    give each field a clear type, default, `title` and `description`."""

    host: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    port: int = Field(default=1234, ge=1, le=65535)
    user: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=63)]

    def address(self) -> str:
        """Where the system is, as people write it."""
        return f"{self.host}:{self.port}"


class ExampleTable(BaseModel):
    """One item to copy, into a table of the same name in the ingestion's namespace."""

    model_config = ConfigDict(extra="forbid")

    name: Identifier = Field(title="Table")
    # Literal["replace", "append", "merge"] (Mode) with the merge capability, and with it a
    # check in the model that a merge item has a primary key.
    mode: Literal["replace", "append"] = Field(description=MODE_DESCRIPTION)
    # With the incremental capability, add: cursor: Identifier | None = None


class ExampleSource(Source):
    """What an ingestion reads: a list of items, and what they share."""

    # The field that lists the items. Each item has a `name`.
    items_field: ClassVar[str] = "tables"

    tables: Annotated[list[ExampleTable], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def _check(self) -> Self:
        unique(self.table_names, "table")
        return self
