from datetime import UTC, datetime

from control_plane.lakekeeper.iceberg import stored_table, table_from_metadata, type_name
from control_plane.ports import StoredObject

# Trimmed from a real loadTable response: two schema versions, a partition spec that
# was changed, and two snapshots.
METADATA = {
    "format-version": 2,
    "location": "s3://ternakdata-1/0193/orders",
    "current-schema-id": 1,
    "schemas": [
        {"schema-id": 0, "type": "struct", "fields": []},
        {
            "schema-id": 1,
            "type": "struct",
            "fields": [
                {"id": 1, "name": "id", "required": True, "type": "long"},
                {"id": 2, "name": "region", "required": False, "type": "string"},
                {
                    "id": 3,
                    "name": "created_at",
                    "required": True,
                    "type": "timestamptz",
                    "doc": "When the order was placed",
                },
                {
                    "id": 4,
                    "name": "items",
                    "required": False,
                    "type": {
                        "type": "list",
                        "element-id": 5,
                        "element-required": True,
                        "element": {
                            "type": "struct",
                            "fields": [
                                {"id": 6, "name": "sku", "required": True, "type": "string"},
                                {"id": 7, "name": "qty", "required": True, "type": "int"},
                            ],
                        },
                    },
                },
                {
                    "id": 8,
                    "name": "tags",
                    "required": False,
                    "type": {
                        "type": "map",
                        "key-id": 9,
                        "key": "string",
                        "value-id": 10,
                        "value-required": False,
                        "value": "string",
                    },
                },
            ],
        },
    ],
    "default-spec-id": 1,
    "partition-specs": [
        {"spec-id": 0, "fields": []},
        {
            "spec-id": 1,
            "fields": [
                {"source-id": 3, "field-id": 1000, "name": "day", "transform": "day"},
                {"source-id": 2, "field-id": 1001, "name": "region", "transform": "identity"},
                {"source-id": 1, "field-id": 1002, "name": "b", "transform": "bucket[16]"},
            ],
        },
    ],
    "current-snapshot-id": 22,
    "snapshots": [
        {
            "snapshot-id": 11,
            "timestamp-ms": 1764576000000,
            "manifest-list": "s3://ternakdata-1/0193/orders/metadata/snap-11.avro",
            "summary": {"operation": "append"},
        },
        {
            "snapshot-id": 22,
            "timestamp-ms": 1764579600000,
            "manifest-list": "s3://ternakdata-1/0193/orders/metadata/snap-22.avro",
            "summary": {"operation": "overwrite", "total-records": "1200"},
        },
    ],
    "properties": {"write.format.default": "parquet"},
}


def test_reads_current_schema_spec_and_snapshot() -> None:
    table = table_from_metadata(("sales", "bronze"), "orders", METADATA)

    assert [(c.name, c.type, c.required) for c in table.columns] == [
        ("id", "long", True),
        ("region", "string", False),
        ("created_at", "timestamptz", True),
        ("items", "list<struct<sku: string, qty: int>>", False),
        ("tags", "map<string, string>", False),
    ]
    assert table.columns[2].doc == "When the order was placed"
    assert table.partitioning == ["day(created_at)", "region", "bucket[16](id)"]
    assert table.current_snapshot is not None
    assert table.current_snapshot.id == 22
    assert table.current_snapshot.committed_at == datetime(2025, 12, 1, 9, 0, tzinfo=UTC)
    assert table.current_snapshot.operation == "overwrite"
    assert table.current_snapshot.total_records == 1200
    assert table.snapshot_count == 2
    assert table.properties == {"write.format.default": "parquet"}


def test_empty_table_has_no_snapshot() -> None:
    metadata = {**METADATA, "snapshots": [], "current-snapshot-id": None}

    table = table_from_metadata(("bronze",), "orders", metadata)

    assert table.current_snapshot is None
    assert table.snapshot_count == 0


def test_primitive_types_pass_through() -> None:
    assert type_name("decimal(10, 2)") == "decimal(10, 2)"


def test_how_a_table_is_stored() -> None:
    location = "s3://ternakdata-1/0193/orders/metadata/2.json"
    loaded = {"metadata-location": location, "metadata": METADATA}

    assert stored_table(loaded) == StoredObject(
        "table", location, "s3://ternakdata-1/0193/orders/metadata/snap-22.avro"
    )
    empty = stored_table({**loaded, "metadata": {**METADATA, "current-snapshot-id": -1}})
    assert empty.manifest_list is None
