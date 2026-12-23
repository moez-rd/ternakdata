from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from control_plane.catalogs.models import (
    RESERVED_SQL_NAMES,
    SQL_NAME_PATTERN,
    Catalog,
    CatalogStatus,
)
from control_plane.grants.access import Reach
from control_plane.ports import Snapshot, Table
from control_plane.projects.schemas import DisplayName
from ternakdata_connectors.types import Identifier


def _not_reserved(name: str) -> str:
    if name in RESERVED_SQL_NAMES:
        raise ValueError(f"'{name}' is reserved")
    return name


SqlName = Annotated[
    str,
    StringConstraints(pattern=SQL_NAME_PATTERN),
    AfterValidator(_not_reserved),
    Field(description="Its name in SQL and in paths, for good. Unique in the project"),
]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


class CatalogCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName
    sql_name: SqlName
    description: Description = ""
    all_people_read: bool = Field(
        default=True,
        description="Whether all people of the project may read it from the start. Without it, "
        "only owners and platform admins do, until an owner gives access",
    )


class CatalogUpdate(BaseModel):
    """Only what is given changes."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    description: Description | None = None


class NamespaceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    namespace: list[Identifier] = Field(
        min_length=1, description="Its levels, outermost first; all but the last must exist"
    )


class CatalogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    display_name: str
    sql_name: str
    description: str
    status: CatalogStatus
    status_message: str | None
    bucket: str
    created_at: datetime
    updated_at: datetime
    may_write: bool = Field(
        description="Whether the caller may write all of it: create and delete namespaces, and "
        "all that can be done in one"
    )
    writable_namespaces: list[list[str]] = Field(
        description="The namespaces, by their levels in lowercase, that the caller may write "
        "with all they hold: create, rename and delete volumes in them, for one. Empty if they "
        "may write all of the catalog. One may not exist yet"
    )

    @classmethod
    def of(cls, catalog: Catalog, writable: Reach) -> Self:
        return cls(
            id=catalog.id,
            display_name=catalog.display_name,
            sql_name=catalog.sql_name,
            description=catalog.description,
            status=catalog.status,
            status_message=catalog.status_message,
            bucket=catalog.bucket,
            created_at=catalog.created_at,
            updated_at=catalog.updated_at,
            may_write=writable.every,
            writable_namespaces=[]
            if writable.every
            else sorted(list(namespace) for namespace in writable.namespaces),
        )


class ColumnInfo(BaseModel):
    name: str
    type: str = Field(description='Iceberg type, such as "long" or "decimal(10, 2)"')
    required: bool
    doc: str | None


class SnapshotInfo(BaseModel):
    # Snapshot ids use all 64 bits; a JSON number that large loses digits in JavaScript.
    id: str = Field(description="The snapshot id, a 64-bit integer written as a string")
    committed_at: datetime
    operation: str | None
    total_records: int | None

    @classmethod
    def of(cls, snapshot: Snapshot) -> Self:
        return cls(
            id=str(snapshot.id),
            committed_at=snapshot.committed_at,
            operation=snapshot.operation,
            total_records=snapshot.total_records,
        )


class TableDescription(BaseModel):
    sql_name: str = Field(description="Name to use in SQL: catalog.namespace.table")
    location: str
    format_version: int
    columns: list[ColumnInfo]
    partitioning: list[str]
    current_snapshot: SnapshotInfo | None = Field(description="None while the table is empty")
    snapshot_count: int
    properties: dict[str, str]

    @classmethod
    def of(cls, catalog: str, table: Table) -> Self:
        snapshot = table.current_snapshot
        return cls(
            sql_name=".".join([catalog, *table.namespace, table.name]),
            location=table.location,
            format_version=table.format_version,
            columns=[ColumnInfo(**vars(column)) for column in table.columns],
            partitioning=list(table.partitioning),
            current_snapshot=SnapshotInfo.of(snapshot) if snapshot else None,
            snapshot_count=table.snapshot_count,
            properties=dict(table.properties),
        )
