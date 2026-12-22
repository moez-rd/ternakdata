from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from control_plane.ids import ShortId
from control_plane.projects.models import ProjectStatus

DisplayName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    Field(description="Unique among its kind in the same place, whatever the case"),
]


class ProjectCreate(BaseModel):
    # Unknown fields are rejected instead of silently ignored.
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName


class ProjectRead(BaseModel):
    # from_attributes: build it straight from a Project row (ProjectRead.model_validate(row)).
    # catalog_server_project_id is left out on purpose: it is an internal detail.
    model_config = ConfigDict(from_attributes=True)

    id: ShortId
    display_name: str
    status: ProjectStatus
    status_message: str | None
    created_at: datetime
    updated_at: datetime
