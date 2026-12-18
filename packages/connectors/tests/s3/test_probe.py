from datetime import UTC, datetime
from typing import Any

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError

from ternakdata_connectors.base import SourceError
from ternakdata_connectors.s3.models import S3Files, S3Settings
from ternakdata_connectors.s3.probe import S3Probe, _errors, _files, _folders

pytestmark = pytest.mark.anyio

KEYS = [
    "invoices/",  # a folder marker
    "invoices/2026/INV-0001.pdf",
    "invoices/2026/INV-0002.pdf",
    "invoices/2026/notes.txt",
    "invoices/readme.pdf",
    "products/images/kopi.png",
    "top.pdf",
]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Pages:
    def __init__(self, keys: list[str]) -> None:
        self.keys = keys

    def paginate(self, Bucket: str, Prefix: str) -> list[dict[str, Any]]:
        modified = datetime(2026, 1, 5, tzinfo=UTC)
        found = [k for k in self.keys if k.startswith(Prefix)]
        return [
            {"Contents": [{"Key": k, "Size": 3, "LastModified": modified, "ETag": '"e"'}]}
            for k in found
        ]


class FakeClient:
    def __init__(self, keys: list[str]) -> None:
        self.keys = keys

    def get_paginator(self, name: str) -> Pages:
        return Pages(self.keys)


def test_folders_are_listed_at_every_depth() -> None:
    folders = _folders(FakeClient(KEYS), "b")  # ty: ignore[invalid-argument-type]

    assert folders == ["invoices/", "invoices/2026/", "products/", "products/images/"]


@pytest.mark.parametrize(
    ("glob", "paths"),
    [
        ("**", ["2026/INV-0001.pdf", "2026/INV-0002.pdf", "2026/notes.txt", "readme.pdf"]),
        ("**/*.pdf", ["2026/INV-0001.pdf", "2026/INV-0002.pdf", "readme.pdf"]),
        ("*.pdf", ["readme.pdf"]),
    ],
)
def test_files_are_those_below_the_prefix_that_the_glob_picks(glob: str, paths: list[str]) -> None:
    item = S3Files(name="invoices", prefix="invoices", glob=glob, mode="append")

    rows = _files(FakeClient(KEYS), "b", item)  # ty: ignore[invalid-argument-type]

    assert [row["path"] for row in rows] == paths
    assert rows[0] == {
        "path": paths[0],
        "size": 3,
        "modified_at": "2026-01-05T00:00:00+00:00",
        "etag": "e",
    }


def test_a_prefix_is_a_folder_not_a_start_of_name() -> None:
    item = S3Files(name="i", prefix="invoices/2026", mode="append")
    keys = ["invoices/2026/a.pdf", "invoices/2026-old/b.pdf"]

    rows = _files(FakeClient(keys), "b", item)  # ty: ignore[invalid-argument-type]

    assert [row["path"] for row in rows] == ["a.pdf"]


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("SignatureDoesNotMatch", "The access key or its secret was refused"),
        ("InvalidAccessKeyId", "The access key or its secret was refused"),
        ("NoSuchBucket", "There is no bucket shop-files"),
        ("AccessDenied", "The access key may not list bucket shop-files"),
        ("SlowDown", "The object storage answered SlowDown"),
    ],
)
def test_errors_are_told_without_the_request(code: str, message: str) -> None:
    error = ClientError({"Error": {"Code": code, "Message": "secret-in-message"}}, "ListObjectsV2")

    with pytest.raises(SourceError) as raised, _errors("shop-files"):
        raise error

    assert str(raised.value) == message


def test_an_unreachable_service_is_a_source_error() -> None:
    with pytest.raises(SourceError, match="Could not reach the object storage"), _errors("b"):
        raise EndpointConnectionError(endpoint_url="https://files.example.com")


async def test_private_endpoints_are_refused_unless_allowed() -> None:
    settings = S3Settings(endpoint_url="http://127.0.0.1:9000", bucket="bbb", access_key_id="k")

    with pytest.raises(SourceError, match="private address"):
        await S3Probe().check(settings, "secret")
