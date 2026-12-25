"""Reads Iceberg table metadata into port types: the REST catalog's loadTable response, and the
manifests in the object storage, which name a table's files.

Field names follow the Iceberg table spec: https://iceberg.apache.org/spec/
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from io import BytesIO
from typing import Any

import fastavro

from control_plane.ports import Column, Namespace, Snapshot, StoredObject, Table

# The status of a manifest's entry for a file that its snapshot removed.
DELETED = 2


def table_from_metadata(namespace: Namespace, name: str, metadata: dict[str, Any]) -> Table:
    schema = _current(metadata["schemas"], "schema-id", metadata.get("current-schema-id"))
    columns = [
        Column(
            name=field["name"],
            type=type_name(field["type"]),
            required=field["required"],
            doc=field.get("doc"),
        )
        for field in schema["fields"]
    ]
    names = {field["id"]: field["name"] for field in schema["fields"]}
    spec = _current(metadata["partition-specs"], "spec-id", metadata.get("default-spec-id"))
    partitioning = [_partition_field(field, names) for field in spec["fields"]]

    current = _current_snapshot(metadata)

    return Table(
        namespace=namespace,
        name=name,
        location=metadata["location"],
        format_version=metadata["format-version"],
        columns=columns,
        partitioning=partitioning,
        current_snapshot=_snapshot(current) if current else None,
        snapshot_count=len(metadata.get("snapshots") or []),
        properties=metadata.get("properties") or {},
    )


def stored_table(loaded: dict[str, Any]) -> StoredObject:
    current = _current_snapshot(loaded["metadata"])
    return StoredObject(
        "table", loaded["metadata-location"], current["manifest-list"] if current else None
    )


def manifests(manifest_list: bytes) -> list[str]:
    """The manifests that a snapshot's manifest list names."""
    return [str(entry["manifest_path"]) for entry in _records(manifest_list)]


def files(manifest: bytes) -> list[str]:
    """The files that a manifest says the table has: of rows, and of deleted rows."""
    return [
        str(entry["data_file"]["file_path"])
        for entry in _records(manifest)
        if entry["status"] != DELETED
    ]


def _records(avro: bytes) -> Iterator[dict[str, Any]]:
    for record in fastavro.reader(BytesIO(avro)):
        assert isinstance(record, dict)
        yield record


def type_name(iceberg_type: str | dict[str, Any]) -> str:
    """Primitive types are strings already; nested types are written like Spark SQL's."""
    if isinstance(iceberg_type, str):
        return iceberg_type
    match iceberg_type["type"]:
        case "struct":
            fields = ", ".join(
                f"{f['name']}: {type_name(f['type'])}" for f in iceberg_type["fields"]
            )
            return f"struct<{fields}>"
        case "list":
            return f"list<{type_name(iceberg_type['element'])}>"
        case "map":
            return f"map<{type_name(iceberg_type['key'])}, {type_name(iceberg_type['value'])}>"
        case other:
            return str(other)


def _current(items: list[dict[str, Any]], key: str, current_id: int | None) -> dict[str, Any]:
    # Format v1 metadata may lack the "current" id; its only schema or spec is then current.
    return next((item for item in items if item[key] == current_id), items[-1])


def _current_snapshot(metadata: dict[str, Any]) -> dict[str, Any] | None:
    current_id = metadata.get("current-snapshot-id")
    snapshots = metadata.get("snapshots") or []
    return next((s for s in snapshots if s["snapshot-id"] == current_id), None)


def _partition_field(field: dict[str, Any], names: dict[int, str]) -> str:
    # A source column inside a struct is not a top-level name; fall back to its id.
    column = names.get(field["source-id"], f"column {field['source-id']}")
    transform = field["transform"]
    return column if transform == "identity" else f"{transform}({column})"


def _snapshot(snapshot: dict[str, Any]) -> Snapshot:
    summary = snapshot.get("summary") or {}
    total = summary.get("total-records")
    return Snapshot(
        id=snapshot["snapshot-id"],
        committed_at=datetime.fromtimestamp(snapshot["timestamp-ms"] / 1000, UTC),
        operation=summary.get("operation"),
        total_records=int(total) if total is not None else None,
    )
