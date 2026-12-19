"""Reads sets of files of a volume as tables: a volume source.

Each set is one dlt resource, named after its table. It lists its files with dlt's
filesystem listing, through the volume signer with a reader run token (no storage key),
and reads only the files new or changed since the last run: modified after the newest file
the last run saw, or then and not seen. replace reads every file each run. The resource's
state keeps that mark, so a full refresh, which resets the state, reads every file again.

Every row gets the file it came from: _file_path (its logical path) and _file_modified_at.
CSV and Parquet are read with pyarrow, in batches; JSON with the standard library.
"""

import json
from collections.abc import Iterator
from datetime import datetime
from typing import IO, Any

import dlt
import pyarrow as pa
import pyarrow.csv
import pyarrow.parquet
from dlt.common.storages.fsspec_filesystem import FileItemDict, glob_files
from dlt.sources import DltResource, DltSource
from s3fs import S3FileSystem

from dlt_runner.spec import VolumeFolder
from ternakdata_connectors.types import write_disposition
from ternakdata_connectors.volume import VolumeSource, VolumeTable

FILE_PATH = "_file_path"
FILE_MODIFIED_AT = "_file_modified_at"
# Rows of a JSON file per page given to dlt.
JSON_PAGE = 1000
# Bytes of a CSV file pyarrow reads at once; it infers the column types from the first.
CSV_BLOCK = 16 * 1024 * 1024
PARQUET_BATCH = 65_536


class FileUnreadable(Exception):
    """A file could not be read as its format. The message names the file."""


def volume_source(source: VolumeSource, folder: VolumeFolder, files: S3FileSystem) -> DltSource:
    """The dlt source of `source`, reading `folder` with `files`, a signed client."""

    @dlt.source(name="volume")
    def tables() -> list[DltResource]:
        return [_table(table, folder, files) for table in source.tables]

    return tables()


def _table(table: VolumeTable, folder: VolumeFolder, files: S3FileSystem) -> DltResource:
    def rows() -> Iterator[Any]:
        state = dlt.current.resource_state()
        listed = _listing(table, folder, files)
        seen = Seen.of(state) if table.mode != "replace" else Seen.none()
        for file in listed:
            if seen.knows(file):
                continue
            yield from _rows(file, table, folder, files)
        state["seen"] = Seen.after(listed, seen).dump()

    hints: dict[str, Any] = {"write_disposition": write_disposition(table.mode)}
    if table.primary_key:
        hints["primary_key"] = table.primary_key
    return dlt.resource(rows, name=table.name, **hints)


def _listing(table: VolumeTable, folder: VolumeFolder, files: S3FileSystem) -> list[Any]:
    """The table's files, oldest first, as dlt's filesystem listing gives them."""
    root = f"s3://{folder.bucket}/{folder.prefix}{table.key_prefix}".rstrip("/")
    listed = [
        file for file in glob_files(files, root, "**") if table.matches(file["relative_path"])
    ]
    return sorted(listed, key=lambda file: (file["modification_date"], file["relative_path"]))


class Seen:
    """The newest modification time the last run saw, and the files modified then."""

    def __init__(self, newest: datetime | None, at_newest: set[str]) -> None:
        self.newest = newest
        self.at_newest = at_newest

    @classmethod
    def none(cls) -> Seen:
        return cls(None, set())

    @classmethod
    def of(cls, state: dict[str, Any]) -> Seen:
        kept = state.get("seen")
        if not kept:
            return cls.none()
        return cls(datetime.fromisoformat(kept["newest"]), set(kept["at_newest"]))

    @classmethod
    def after(cls, listed: list[Any], before: Seen) -> Seen:
        """What a run that read `listed` (or knew them) has seen."""
        if not listed:
            return before
        newest = listed[-1]["modification_date"]
        at_newest = {f["file_url"] for f in listed if f["modification_date"] == newest}
        if before.newest == newest:
            at_newest |= before.at_newest
        return cls(newest, at_newest)

    def knows(self, file: Any) -> bool:
        """Whether a run read the file as it is now."""
        modified = file["modification_date"]
        if self.newest is None or modified > self.newest:
            return False
        return modified < self.newest or file["file_url"] in self.at_newest

    def dump(self) -> dict[str, Any] | None:
        if self.newest is None:
            return None
        return {"newest": self.newest.isoformat(), "at_newest": sorted(self.at_newest)}


def logical_path(file: Any, folder: VolumeFolder) -> str:
    """The file's path as people name it: volume://catalog/namespace/volume/path."""
    key = file["file_url"].removeprefix(f"s3://{folder.bucket}/")
    return folder.path + key.removeprefix(folder.prefix)


def _rows(
    file: Any, table: VolumeTable, folder: VolumeFolder, files: S3FileSystem
) -> Iterator[Any]:
    path = logical_path(file, folder)
    modified = file["modification_date"]
    try:
        # "auto" opens .gz and other compressed files as what they hold.
        with FileItemDict(file, files).open(mode="rb", compression="auto") as stream:
            match table.format:
                case "csv":
                    batches = pyarrow.csv.open_csv(
                        stream, read_options=pyarrow.csv.ReadOptions(block_size=CSV_BLOCK)
                    )
                    for batch in batches:
                        yield _with_file(batch, path, modified)
                case "parquet":
                    for batch in pyarrow.parquet.ParquetFile(stream).iter_batches(PARQUET_BATCH):
                        yield _with_file(batch, path, modified)
                case "jsonl":
                    yield from _pages(_json_lines(stream), path, modified)
                case "json":
                    yield from _pages(_json_document(stream), path, modified)
    except FileUnreadable:
        raise
    except Exception as exc:
        lines = str(exc).strip().splitlines()
        reason = f"{type(exc).__name__}: {lines[0]}" if lines else type(exc).__name__
        raise FileUnreadable(f"{path} is not {table.format}: {reason}") from None


def _with_file(batch: pa.RecordBatch, path: str, modified: datetime) -> pa.Table:
    rows = batch.num_rows
    return (
        pa.Table.from_batches([batch])
        .append_column(FILE_PATH, pa.array([path] * rows, pa.string()))
        .append_column(FILE_MODIFIED_AT, pa.array([modified] * rows, pa.timestamp("us", "UTC")))
    )


def _json_lines(stream: IO[bytes]) -> Iterator[Any]:
    for number, line in enumerate(stream, start=1):
        if line.strip():
            try:
                yield json.loads(line)
            except ValueError as exc:
                raise ValueError(f"line {number}: {exc}") from None


def _json_document(stream: IO[bytes]) -> Iterator[Any]:
    document = json.load(stream)
    yield from document if isinstance(document, list) else [document]


def _pages(values: Iterator[Any], path: str, modified: datetime) -> Iterator[list[dict[str, Any]]]:
    page: list[dict[str, Any]] = []
    for value in values:
        if not isinstance(value, dict):
            raise ValueError(f"each row must be a JSON object, not {type(value).__name__}")
        page.append(value | {FILE_PATH: path, FILE_MODIFIED_AT: modified})
        if len(page) == JSON_PAGE:
            yield page
            page = []
    if page:
        yield page
