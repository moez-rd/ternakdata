"""What connectors of SQL databases share: the table to copy, and how dlt reads it."""

from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ternakdata_connectors.types import MODE_DESCRIPTION, Identifier, Mode, write_disposition


class SqlTable(BaseModel):
    """One table to copy, into a table of the same name in the ingestion's namespace."""

    model_config = ConfigDict(extra="forbid")

    name: Identifier = Field(title="Table")
    mode: Mode = Field(description=MODE_DESCRIPTION)
    primary_key: list[Identifier] = Field(default=[], title="Primary key")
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


def hints(table: SqlTable) -> dict[str, Any]:
    """The dlt hints of a table's resource: key, cursor and write disposition."""
    import dlt

    result: dict[str, Any] = {}
    if table.primary_key:
        result["primary_key"] = table.primary_key
    if table.cursor is not None:
        result["incremental"] = dlt.sources.incremental(table.cursor)
    result["write_disposition"] = write_disposition(table.mode)
    return result
