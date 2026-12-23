"""The ids URLs and the API use for what a project holds: the last segment of its UUID.

A UUIDv7 starts with the time it was made, so its first characters are the same for all that
is made within a minute. The last segment is random enough to be unique by itself, and the
database makes sure that it is.
"""

import uuid
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, StringConstraints
from sqlalchemy import Computed, String, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import MappedColumn, mapped_column

LENGTH = 12


def short_id(full: uuid.UUID) -> str:
    return str(full)[-LENGTH:]


async def new_id(session: AsyncSession, *models: Any) -> uuid.UUID:
    """An id for a new row of each of `models`, whose short id no other row of them has."""
    while True:
        full = uuid.uuid7()
        taken = [exists().where(model.short_id == short_id(full)) for model in models]
        if not await session.scalar(select(or_(*taken))):
            return full


def short_id_column() -> MappedColumn[str]:
    """The short id of the row's `id`, kept by the database to find the row by."""
    return mapped_column(
        String(LENGTH), Computed(f"right(id::text, {LENGTH})", persisted=True), unique=True
    )


def _shorten(value: Any) -> Any:
    return short_id(value) if isinstance(value, uuid.UUID) else value


# Read from a row, its UUID becomes the short id.
ShortId = Annotated[
    str, BeforeValidator(_shorten), StringConstraints(pattern=rf"^[0-9a-f]{{{LENGTH}}}$")
]


class NamedRef(BaseModel):
    """Another thing, by its id and its name now."""

    model_config = ConfigDict(from_attributes=True)

    id: ShortId
    display_name: str
