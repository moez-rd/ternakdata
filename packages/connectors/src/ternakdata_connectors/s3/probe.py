"""Checks an S3-compatible connection and looks inside its bucket, with boto3.

boto3 blocks, so each call runs in a worker thread.
"""

from collections.abc import Generator, Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from anyio import to_thread
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from ternakdata_connectors.base import Probe, Sample, SourceError, SourceObject
from ternakdata_connectors.rest_api.probe import check_public
from ternakdata_connectors.s3.models import S3Files, S3Settings

if TYPE_CHECKING:
    from types_boto3_s3 import S3Client

SAMPLE_FILES = 20
# How many keys looking inside a bucket reads at most, so a large bucket answers quickly.
MAX_KEYS = 10_000
MAX_FOLDERS = 500
REFUSED = {"InvalidAccessKeyId", "SignatureDoesNotMatch", "InvalidToken", "ExpiredToken"}


class S3Probe(Probe[S3Settings]):
    def __init__(self, allow_private: bool = False) -> None:
        self.allow_private = allow_private

    async def check(self, settings: S3Settings, secret: str | None) -> None:
        client = await self._client(settings, secret)
        await to_thread.run_sync(_first_key, client, settings.bucket)

    async def list_objects(
        self, settings: S3Settings, secret: str | None, scope: Any
    ) -> list[SourceObject]:
        """The bucket's folders, at every depth, as `a/b/`. Files have no columns."""
        client = await self._client(settings, secret)
        folders = await to_thread.run_sync(_folders, client, settings.bucket)
        return [SourceObject(name=folder, columns=[], primary_key=[]) for folder in folders]

    async def sample(
        self, settings: S3Settings, secret: str | None, item: S3Files, parent: Any
    ) -> Sample:
        """The first files the item copies: path below the prefix, size, modification time
        and etag."""
        client = await self._client(settings, secret)
        rows = await to_thread.run_sync(_files, client, settings.bucket, item)
        return Sample(
            url=f"{settings.address()}/{item.key_prefix}",
            data_selector=None,
            rows=rows[:SAMPLE_FILES],
            row_count=len(rows),
        )

    async def _client(self, settings: S3Settings, secret: str | None) -> S3Client:
        if not self.allow_private:
            await check_public(urlsplit(settings.endpoint()).hostname or "")
        return client_for(settings, secret)


def client_for(settings: S3Settings, secret: str | None) -> S3Client:
    """A boto3 client for the connection: its own session, so nothing is read from ~/.aws
    or AWS_* variables."""
    import boto3

    session = boto3.session.Session(
        aws_access_key_id=settings.access_key_id,
        aws_secret_access_key=secret or "",
        region_name=settings.region,
    )
    return session.client(
        "s3",
        endpoint_url=settings.endpoint_url,
        config=Config(
            s3={"addressing_style": settings.addressing},
            connect_timeout=5,
            read_timeout=15,
            retries={"mode": "standard", "max_attempts": 2},
            # Only where S3 requires them, which S3-compatible services all accept.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )


def _first_key(client: S3Client, bucket: str) -> None:
    """Lists the bucket, to see that the key may."""
    with _errors(bucket):
        client.list_objects_v2(Bucket=bucket, MaxKeys=1)


def _keys(client: S3Client, bucket: str, prefix: str = "") -> Iterator[dict[str, Any]]:
    """The bucket's objects under `prefix`, up to MAX_KEYS of them."""
    seen = 0
    with _errors(bucket):
        pages = client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
        for page in pages:
            for item in page.get("Contents", []):
                yield dict(item)
                seen += 1
                if seen >= MAX_KEYS:
                    return


def _folders(client: S3Client, bucket: str) -> list[str]:
    folders: set[str] = set()
    for item in _keys(client, bucket):
        parts = item["Key"].split("/")[:-1]
        folders.update("/".join(parts[: depth + 1]) + "/" for depth in range(len(parts)))
    return sorted(folders)[:MAX_FOLDERS]


def _files(client: S3Client, bucket: str, item: S3Files) -> list[dict[str, Any]]:
    rows = []
    for found in _keys(client, bucket, item.key_prefix):
        path = found["Key"].removeprefix(item.key_prefix)
        # A folder marker, as some tools write, is not a file.
        if not path or path.endswith("/") or not item.matches(path):
            continue
        modified: datetime = found["LastModified"]
        rows.append(
            {
                "path": path,
                "size": found["Size"],
                "modified_at": modified.isoformat(),
                "etag": found["ETag"].strip('"'),
            }
        )
    return rows


@contextmanager
def _errors(bucket: str) -> Generator[None]:
    """S3's errors as SourceError, in words that never hold the secret."""
    try:
        yield
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "unknown")
        if code in REFUSED:
            raise SourceError("The access key or its secret was refused") from None
        if code in ("NoSuchBucket", "404"):
            raise SourceError(f"There is no bucket {bucket}") from None
        if code in ("AccessDenied", "403"):
            raise SourceError(f"The access key may not list bucket {bucket}") from None
        raise SourceError(f"The object storage answered {code}") from None
    except BotoCoreError as exc:
        raise SourceError(f"Could not reach the object storage ({type(exc).__name__})") from None
