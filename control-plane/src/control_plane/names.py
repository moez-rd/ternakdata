"""The names people give things: unique among their kind in the same place."""

import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.errors import NameTakenError


@dataclass(frozen=True)
class Names:
    """The names in use where a name must be unique: of one kind of thing, in one place."""

    noun: str  # "ingestion", for messages
    model: Any  # has the columns id and display_name
    within: tuple[ColumnElement[bool], ...] = ()

    async def check_free(
        self, session: AsyncSession, name: str, *, besides: uuid.UUID | None = None
    ) -> None:
        """Refuses a name another one has, in any case. `besides` is the one renamed."""
        query = select(self.model.display_name).where(
            func.lower(self.model.display_name) == func.lower(name), *self.within
        )
        if besides is not None:
            query = query.where(self.model.id != besides)
        other = await session.scalar(query.limit(1))
        if other is not None:
            raise NameTakenError(f"Another {self.noun} is named '{other}': choose another name")


@asynccontextmanager
async def saving_name(session: AsyncSession) -> AsyncGenerator[None]:
    """For a block that sends a new or changed name to the database, which refuses one that
    another request took after it was checked."""
    try:
        yield
    except IntegrityError:
        await session.rollback()
        raise NameTakenError("The name was taken meanwhile: choose another name") from None


async def commit_named(session: AsyncSession) -> None:
    """Commits a new or changed name, as in saving_name."""
    async with saving_name(session):
        await session.commit()
