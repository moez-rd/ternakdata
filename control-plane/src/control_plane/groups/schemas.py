from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from control_plane.ids import ShortId
from control_plane.members.schemas import MemberRead
from control_plane.projects.schemas import DisplayName


class GroupCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName


class GroupUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName


class GroupRead(BaseModel):
    id: ShortId
    display_name: str
    members: list[MemberRead] = Field(
        description="Its people and service accounts, in the order in which they joined the project"
    )
    grants: int = Field(description="How many grants it has. They go when it is deleted")
    created_at: datetime
