from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from control_plane.ids import NamedRef, ShortId
from control_plane.targets.models import Target, TargetKind

RUN_AS_ID = "The service account of the project its runs run as, whoever starts them"
RUN_AS = "The service account its runs run as"
USE_PERMISSION = (
    "Whether you have use permission on its run-as account: to start runs with other than the "
    "default parameters, and to publish a transformation"
)
MISSING_GRANTS = (
    "What its run-as account lacks: its runs fail at their start until an owner gives it. Only "
    "what is known before a run: where it writes, and the volume it reads"
)
CodeSecret = Annotated[SecretStr, Field(max_length=1000)]
CODE_SECRET = "The code source's secret, such as a Git access token. Never shown again"
HAS_CODE_SECRET = "Whether a secret is saved; it is never shown"
# Of a catalog: its name in SQL.
CatalogName = Annotated[str, Field(min_length=1, max_length=40)]


class TargetRef(BaseModel):
    """Identifies a runnable target within a project by its kind and id."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    kind: TargetKind
    id: ShortId


class TargetRead(NamedRef):
    """A runnable target, with its name."""

    kind: TargetKind

    @classmethod
    def of(cls, target: Target) -> Self:
        return cls.model_validate(target)
