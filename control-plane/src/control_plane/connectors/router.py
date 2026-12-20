"""The kinds of connection there are, and the volume source, for clients that build their
forms from them."""

from typing import Any, Literal, get_args

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ternakdata_connectors import volume
from ternakdata_connectors.base import Capability, Connector, Reads
from ternakdata_connectors.registry import CONNECTORS

router = APIRouter(tags=["connectors"])

CAPABILITIES: tuple[Capability, ...] = get_args(Capability)


class SecretRead(BaseModel):
    label: str = Field(description="Its field's name in a form, such as Password")
    description: str
    always: bool = Field(description="False: only some settings take one")


class ConnectorRead(BaseModel):
    kind: str
    title: str
    capabilities: list[Capability] = Field(
        description="What it can do. Offer only these actions and controls"
    )
    reads: Reads = Field(
        description="rows: each item into a table. files: each item's files into a folder of a "
        "volume; listing objects lists folders, and a sample lists files"
    )
    readable: bool = Field(
        description="Whether ingestions read through it. False: only a Python ingestion's code "
        "uses its settings and secret (custom)"
    )
    secret: SecretRead
    settings_schema: dict[str, Any] = Field(description="The JSON Schema of its settings")
    source_schema: dict[str, Any] | None = Field(
        description="The JSON Schema of what an ingestion reads through it. Null when only "
        "code reads it"
    )
    source_items: str | None = Field(
        description="The source field that lists its items, each copied into the table of its "
        "name. Null when only code reads it"
    )
    source_scope: str | None = Field(
        description="The source field that listing objects lists within, such as a schema"
    )

    @classmethod
    def of(cls, connector: Connector[Any, Any]) -> ConnectorRead:
        source = connector.source
        return cls(
            kind=connector.kind,
            title=connector.title,
            capabilities=[c for c in CAPABILITIES if c in connector.capabilities],
            reads=connector.reads,
            readable=connector.readable,
            secret=SecretRead(
                label=connector.secret.label,
                description=connector.secret.description,
                always=connector.secret.always,
            ),
            settings_schema=connector.settings.model_json_schema(),
            source_schema=None if source is None else source.model_json_schema(),
            source_items=None if source is None else source.items_field,
            source_scope=None if source is None else source.scope_field,
        )


class VolumeSourceRead(BaseModel):
    kind: Literal["volume"]
    title: str
    capabilities: list[Capability] = Field(description="What it can do, as a connector's")
    source_schema: dict[str, Any] = Field(
        description="The JSON Schema of what an ingestion reads from a volume, without the "
        "volume itself"
    )
    source_items: str = Field(
        description="The source field that lists its items, each loaded into the table of its name"
    )


@router.get("/connectors")
async def list_connectors() -> list[ConnectorRead]:
    """Every kind of connection, with what it can do and the JSON Schemas of its settings and
    source."""
    return [ConnectorRead.of(connector) for connector in CONNECTORS.values()]


@router.get("/volume-source")
async def get_volume_source() -> VolumeSourceRead:
    """What an ingestion that reads files of a volume, with no connection, takes as its
    source: sets of files, each loaded into a table."""
    return VolumeSourceRead(
        kind="volume",
        title=volume.TITLE,
        capabilities=[c for c in CAPABILITIES if c in volume.CAPABILITIES],
        source_schema=volume.VolumeSource.model_json_schema(),
        source_items=volume.VolumeSource.items_field,
    )
