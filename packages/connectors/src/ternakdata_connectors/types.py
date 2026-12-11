"""Types that more than one connector uses."""

from typing import Annotated, Any, Literal

from pydantic import Field

# A plain SQL identifier, as dlt and Iceberg keep it: for schemas, tables and columns.
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=63)]

Mode = Literal["replace", "append", "merge"]
MODE_DESCRIPTION = (
    "replace: copy it all each run. append: add rows; with a cursor, only rows past the last "
    "run's cursor. merge: upsert rows by primary key"
)


def write_disposition(mode: Mode) -> Any:
    """A mode as dlt's write_disposition takes it."""
    if mode == "merge":
        return {"disposition": "merge", "strategy": "upsert"}
    return mode


def unique(names: list[str], noun: str) -> None:
    if len(names) != len(set(names)):
        raise ValueError(f"each {noun} may be listed once")
