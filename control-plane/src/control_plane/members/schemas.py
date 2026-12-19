from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from control_plane.members.models import ProjectRole
from control_plane.users.schemas import UserRef


class MemberAdd(UserRef):
    role: ProjectRole = ProjectRole.MEMBER


class MemberUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: ProjectRole


class MemberRead(BaseModel):
    user_id: UUID
    email: str | None
    name: str | None = Field(description="A service account's name")
    display_name: str | None
    picture: str | None
    pending: bool  # registered, but has not logged in yet
    role: ProjectRole
