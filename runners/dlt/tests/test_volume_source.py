import gzip
import io
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pyarrow as pa
import pyarrow.parquet
import pytest

from dlt_runner.spec import CatalogAuth, VolumeFolder
from dlt_runner.volume_source import FileUnreadable, Seen, _rows, logical_path
from ternakdata_connectors.volume import VolumeTable

FOLDER = VolumeFolder(
    endpoint="http://rustfs:9000",
    bucket="b",
    prefix="volumes/01a24b26/",
    path="volume://lab/landing/uploads/",
    signer_uri="http://control-plane:8000/volume-signer",
    auth=CatalogAuth(token="t", exchange_url="http://control-plane:8000/oauth/token"),
)
MONDAY = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


def file(path: str, content: bytes, modified: datetime = MONDAY, **extra: Any) -> dict[str, Any]:
    """A file item as dlt's listing gives it, with its bytes already read."""
    return {
        "file_url": f"s3://b/volumes/01a24b26/{path}",
        "file_name": path.rsplit("/", 1)[-1],
        "relative_path": path,
        "mime_type": "",
        "modification_date": modified,
        "file_content": content,
        **extra,
    }


def rows(item: dict[str, Any], format: str) -> list[dict[str, Any]]:
    table = VolumeTable.model_validate({"name": "sales", "format": format})
    found: list[dict[str, Any]] = []
    for page in _rows(item, table, FOLDER, None):  # ty: ignore[invalid-argument-type]
        found += page.to_pylist() if isinstance(page, pa.Table) else page
    return found


def parquet(data: dict[str, list[Any]]) -> bytes:
    out = io.BytesIO()
    pyarrow.parquet.write_table(pa.table(data), out)
    return out.getvalue()


SALES = [{"id": 1, "total": 9.5}, {"id": 2, "total": 12.0}]


@pytest.mark.parametrize(
    ("format", "content"),
    [
        ("csv", b"id,total\n1,9.5\n2,12.0\n"),
        ("jsonl", b'{"id": 1, "total": 9.5}\n\n{"id": 2, "total": 12.0}\n'),
        ("json", json.dumps(SALES).encode()),
        ("parquet", parquet({"id": [1, 2], "total": [9.5, 12.0]})),
    ],
)
def test_each_format_gives_rows_with_their_file(format: str, content: bytes) -> None:
    found = rows(file("sales/2026/12.x", content), format)

    assert [{"id": row["id"], "total": row["total"]} for row in found] == SALES
    for row in found:
        assert row["_file_path"] == "volume://lab/landing/uploads/sales/2026/12.x"
        assert row["_file_modified_at"] == MONDAY


def test_a_json_object_is_one_row() -> None:
    assert rows(file("one.json", b'{"id": 1}'), "json")[0]["id"] == 1


def test_a_gzipped_file_is_read_as_what_it_holds() -> None:
    item = file("sales.csv.gz", gzip.compress(b"id\n7\n"), encoding="gzip")

    assert rows(item, "csv")[0]["id"] == 7


@pytest.mark.parametrize(
    ("format", "content", "reason"),
    [
        ("json", b"[1, 2]", "each row must be a JSON object"),
        ("jsonl", b'{"id": 1}\nnot json\n', "line 2"),
        ("parquet", b"id,total\n1,9.5\n", "ArrowInvalid"),
    ],
)
def test_a_file_that_is_not_its_format_names_the_file(
    format: str, content: bytes, reason: str
) -> None:
    with pytest.raises(FileUnreadable, match=reason) as raised:
        rows(file("bad/sales.x", content), format)

    assert str(raised.value).startswith(f"volume://lab/landing/uploads/bad/sales.x is not {format}")


def test_the_logical_path_keeps_the_path_in_the_volume() -> None:
    assert logical_path(file("a b/ü.csv", b""), FOLDER) == "volume://lab/landing/uploads/a b/ü.csv"


def test_a_run_reads_only_files_new_or_changed_since_the_last() -> None:
    first = [file("a.csv", b""), file("b.csv", b"")]
    seen = Seen.after(first, Seen.none())

    assert all(seen.knows(item) for item in first)
    assert not Seen.none().knows(first[0])
    # Changed: modified later. New: modified at the same time as the newest seen, unseen.
    assert not seen.knows(file("a.csv", b"", MONDAY + timedelta(seconds=1)))
    assert not seen.knows(file("c.csv", b""))
    assert seen.knows(file("old.csv", b"", MONDAY - timedelta(days=1)))


def test_what_was_seen_survives_the_state() -> None:
    later = MONDAY + timedelta(hours=1)
    seen = Seen.after([file("a.csv", b""), file("b.csv", b"", later)], Seen.none())
    kept = Seen.of({"seen": json.loads(json.dumps(seen.dump()))})

    assert kept.newest == later
    assert kept.at_newest == {"s3://b/volumes/01a24b26/b.csv"}
    # Nothing listed: what was seen stays.
    assert Seen.after([], kept).dump() == seen.dump()
    # A file at the same newest time joins those seen.
    both = Seen.after([file("c.csv", b"", later)], kept)
    assert both.at_newest == {"s3://b/volumes/01a24b26/b.csv", "s3://b/volumes/01a24b26/c.csv"}
