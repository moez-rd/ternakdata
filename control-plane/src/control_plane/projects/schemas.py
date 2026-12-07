from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

from control_plane.projects.models import SLUG_PATTERN, ProjectStatus

# The console shows the form for a new resource at <list>/new.
RESERVED_SLUGS = frozenset({"new"})


def _not_reserved(slug: str) -> str:
    if slug in RESERVED_SLUGS:
        raise ValueError(f"'{slug}' is reserved")
    return slug


Slug = Annotated[str, StringConstraints(pattern=SLUG_PATTERN), AfterValidator(_not_reserved)]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class ProjectCreate(BaseModel):
    # Unknown fields are rejected instead of silently ignored.
    model_config = ConfigDict(extra="forbid")

    slug: Slug
    display_name: DisplayName


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName


class ProjectRead(BaseModel):
    # from_attributes: build it straight from a Project row (ProjectRead.model_validate(row)).
    # catalog_server_project_id is left out on purpose: it is an internal detail.
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slug: str
    display_name: str
    status: ProjectStatus
    status_message: str | None
    created_at: datetime
    updated_at: datetime
