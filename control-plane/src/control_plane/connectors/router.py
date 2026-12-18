"""The kinds of connection there are, for clients that build their forms from them."""

from typing import Any, get_args

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ternakdata_connectors.base import Capability, Connector, Reads
from ternakdata_connectors.registry import CONNECTORS

router = APIRouter(prefix="/connectors", tags=["connectors"])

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
    secret: SecretRead
    settings_schema: dict[str, Any] = Field(description="The JSON Schema of its settings")
    source_schema: dict[str, Any] = Field(
        description="The JSON Schema of what an ingestion reads through it"
    )
    source_items: str = Field(
        description="The source field that lists its items, each copied into the table of its name"
    )
    source_scope: str | None = Field(
        description="The source field that listing objects lists within, such as a schema"
    )

    @classmethod
    def of(cls, connector: Connector[Any, Any]) -> ConnectorRead:
        return cls(
            kind=connector.kind,
            title=connector.title,
            capabilities=[c for c in CAPABILITIES if c in connector.capabilities],
            reads=connector.reads,
            secret=SecretRead(
                label=connector.secret.label,
                description=connector.secret.description,
                always=connector.secret.always,
            ),
            settings_schema=connector.settings.model_json_schema(),
            source_schema=connector.source.model_json_schema(),
            source_items=connector.source.items_field,
            source_scope=connector.source.scope_field,
        )


@router.get("")
async def list_connectors() -> list[ConnectorRead]:
    """Every kind of connection, with what it can do and the JSON Schemas of its settings and
    source."""
    return [ConnectorRead.of(connector) for connector in CONNECTORS.values()]
