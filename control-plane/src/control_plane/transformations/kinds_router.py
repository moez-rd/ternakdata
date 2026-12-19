"""The kinds of transformation and of code source there are, for clients that build their
forms from them."""

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from control_plane.transformations.code_sources.registry import CODE_SOURCES
from control_plane.transformations.kinds.registry import KINDS

router = APIRouter(tags=["transformations"])


class TransformationKindRead(BaseModel):
    kind: str
    title: str
    settings_schema: dict[str, Any] = Field(description="The JSON Schema of its settings")
    run_request_schema: dict[str, Any] = Field(
        description="The JSON Schema of what one run is asked to do"
    )


class CodeSecretRead(BaseModel):
    label: str = Field(description="Its field's name in a form, such as Access token")
    description: str


class CodeSourceRead(BaseModel):
    kind: str
    title: str
    settings_schema: dict[str, Any] = Field(description="The JSON Schema of its settings")
    secret: CodeSecretRead | None = Field(description="Null: it takes no secret")
    published: bool = Field(
        description="Runs run only the versions an owner publishes, never the live code"
    )


@router.get("/transformation-kinds")
async def list_transformation_kinds() -> list[TransformationKindRead]:
    """Every kind of transformation, with the JSON Schemas of its settings and run requests."""
    return [
        TransformationKindRead(
            kind=kind.kind,
            title=kind.title,
            settings_schema=kind.settings.model_json_schema(),
            run_request_schema=kind.run_request.model_json_schema(),
        )
        for kind in KINDS.values()
    ]


@router.get("/code-sources")
async def list_code_sources() -> list[CodeSourceRead]:
    """Every kind of code source, with the JSON Schema of its settings and its secret."""
    return [
        CodeSourceRead(
            kind=source.kind,
            published=source.settings.published,
            title=source.title,
            settings_schema=source.settings.model_json_schema(),
            secret=CodeSecretRead(label=source.secret.label, description=source.secret.description)
            if source.secret is not None
            else None,
        )
        for source in CODE_SOURCES.values()
    ]
