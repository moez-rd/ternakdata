from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

from control_plane.catalogs.models import RESERVED_SLUGS, SLUG_PATTERN, CatalogStatus
from control_plane.projects.schemas import DisplayName


def _not_reserved(slug: str) -> str:
    if slug in RESERVED_SLUGS:
        raise ValueError(f"'{slug}' is reserved")
    return slug


Slug = Annotated[str, StringConstraints(pattern=SLUG_PATTERN), AfterValidator(_not_reserved)]


class CatalogCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: Slug
    display_name: DisplayName


class CatalogUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName


class CatalogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slug: str
    display_name: str
    status: CatalogStatus
    status_message: str | None
    bucket: str
    created_at: datetime
    updated_at: datetime
