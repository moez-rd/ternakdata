from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field

from control_plane.targets.models import Target, TargetKind

Reference = Annotated[str, Field(min_length=1, max_length=40)]


class TargetRef(BaseModel):
    """Identifies a runnable target within a project by its kind and slug."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    kind: TargetKind
    slug: Reference

    @classmethod
    def of(cls, target: Target) -> Self:
        return cls(kind=target.kind, slug=target.slug)
