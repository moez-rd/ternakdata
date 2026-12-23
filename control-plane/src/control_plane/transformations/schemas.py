from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter

from control_plane.access import UsableAccounts
from control_plane.code_sources.registry import Code
from control_plane.grants.schemas import MissingGrantRead
from control_plane.ids import ShortId
from control_plane.ingestions.schemas import Identifier
from control_plane.projects.schemas import DisplayName
from control_plane.targets.schemas import (
    MISSING_GRANTS,
    RUN_AS,
    RUN_AS_ID,
    USE_PERMISSION,
    CatalogName,
)
from control_plane.transformations.kinds.registry import variants
from control_plane.transformations.models import Transformation
from control_plane.users.schemas import RunAsRead

CodeSecret = Annotated[SecretStr, Field(max_length=1000)]


class TransformationCreateBase(BaseModel):
    """What every kind of transformation is created with. TransformationCreate is one of
    each kind."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName
    kind: str
    settings: BaseModel
    code: Code = Field(description="Where the code is")
    code_secret: CodeSecret | None = Field(
        default=None,
        description="The code source's secret, such as a Git access token. Never shown again",
    )
    catalog: CatalogName = Field(description="Name in SQL of a catalog of the project, to write to")
    namespace: Identifier = Field(
        description="Where tables are written when the code names no namespace of its own"
    )
    run_as_id: ShortId = Field(description=RUN_AS_ID)


class TransformationReadBase(BaseModel):
    id: ShortId
    display_name: str
    kind: str
    settings: BaseModel
    code: Code
    code_location: str = Field(description="Where the code is, as people write it")
    has_code_secret: bool = Field(description="Whether a secret is saved; it is never shown")
    catalog: str
    namespace: str
    run_as: RunAsRead = Field(description=RUN_AS)
    use_permission: bool = Field(description=USE_PERMISSION)
    missing_grants: list[MissingGrantRead] = Field(description=MISSING_GRANTS)
    published_version: int | None = Field(
        description="The latest version, which runs run: code from a workspace only. Null "
        "until one is published"
    )
    created_at: datetime
    updated_at: datetime


if TYPE_CHECKING:
    TransformationCreate = TransformationCreateBase
    TransformationRead = TransformationReadBase
else:
    # DbtTransformationCreate, ...: one per kind.
    TransformationCreate = variants(
        TransformationCreateBase,
        "TransformationCreate",
        lambda kind: {"settings": (kind.settings, Field(default_factory=kind.settings))},
    )
    TransformationRead = variants(
        TransformationReadBase,
        "TransformationRead",
        lambda kind: {"settings": (kind.settings, ...)},
    )

_read: TypeAdapter[TransformationReadBase] = TypeAdapter(TransformationRead)


def transformation_read(
    transformation: Transformation,
    usable: UsableAccounts,
    missing_grants: list[MissingGrantRead],
) -> TransformationReadBase:
    code = transformation.code_source()
    workspace = transformation.workspace
    return _read.validate_python(
        {
            "id": transformation.id,
            "display_name": transformation.display_name,
            "kind": transformation.transformation_kind,
            "settings": transformation.settings,
            "code": code.model_dump(mode="json"),
            "code_location": code.location(workspace.display_name if workspace else None),
            "has_code_secret": transformation.sealed_code_secret is not None,
            "catalog": transformation.catalog.sql_name,
            "namespace": transformation.namespace,
            "run_as": transformation.run_as,
            "use_permission": transformation.run_as_id in usable,
            "missing_grants": missing_grants,
            "published_version": transformation.published_version if code.published else None,
            "created_at": transformation.created_at,
            "updated_at": transformation.updated_at,
        }
    )


class TransformationUpdate(BaseModel):
    """Only what is given changes. New code settings that may not keep the saved secret
    (another Git server) remove it, unless code_secret gives a new one."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    # Checked against the transformation's own kind, in the service.
    settings: dict[str, Any] | None = Field(
        default=None, description="Of the transformation's kind"
    )
    code: Code | None = None
    code_secret: CodeSecret | None = Field(default=None, description="Empty to remove it")
    catalog: CatalogName | None = None
    namespace: Identifier | None = None
    run_as_id: ShortId | None = None
