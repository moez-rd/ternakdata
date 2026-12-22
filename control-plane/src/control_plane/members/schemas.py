from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from control_plane.members.models import ProjectRole
from control_plane.users.schemas import Email, ServiceAccountRef


class MemberAdd(BaseModel):
    """A person, registered now if they are not yet. A service account is a member of its
    own project from the start, and of no other."""

    model_config = ConfigDict(extra="forbid")

    email: Email
    role: ProjectRole = ProjectRole.MEMBER


class MemberUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: ProjectRole


class MemberRead(BaseModel):
    user_id: UUID
    email: str | None
    service_account: ServiceAccountRef | None = Field(description="Unset for a person")
    display_name: str | None
    picture: str | None
    pending: bool  # registered, but has not logged in yet
    role: ProjectRole
