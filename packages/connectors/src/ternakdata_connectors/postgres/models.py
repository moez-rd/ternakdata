from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ternakdata_connectors.base import Settings, Source
from ternakdata_connectors.types import MODE_DESCRIPTION, Identifier, Mode, unique

SslMode = Literal["disable", "allow", "prefer", "require", "verify-ca", "verify-full"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=63)]


class PostgresSettings(Settings):
    host: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    port: int = Field(default=5432, ge=1, le=65535)
    database: Name
    user: Name
    sslmode: SslMode = Field(
        default="prefer",
        description="As libpq's sslmode. verify-full checks the server's certificate and name",
    )


class PostgresTable(BaseModel):
    """One table to copy, into a table of the same name in the ingestion's namespace."""

    model_config = ConfigDict(extra="forbid")

    name: Identifier
    mode: Mode = Field(description=MODE_DESCRIPTION)
    primary_key: list[Identifier] = []
    cursor: Identifier | None = Field(
        default=None, description="A column that grows when a row is added or changed"
    )

    @model_validator(mode="after")
    def _check_mode(self) -> Self:
        if self.mode == "merge" and not self.primary_key:
            raise ValueError(f"table {self.name}: merge needs a primary_key")
        if self.mode == "merge" and self.cursor is None:
            raise ValueError(f"table {self.name}: merge needs a cursor")
        if self.mode == "replace" and self.cursor is not None:
            raise ValueError(f"table {self.name}: replace copies everything, so it takes no cursor")
        return self


class PostgresSource(Source):
    db_schema: Identifier = Field(default="public", description="The PostgreSQL schema")
    tables: Annotated[list[PostgresTable], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def _check(self) -> Self:
        unique(self.table_names, "table")
        return self

    @property
    def table_names(self) -> list[str]:
        return [table.name for table in self.tables]
