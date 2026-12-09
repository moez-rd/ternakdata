from collections.abc import Generator
from contextlib import contextmanager
from typing import TYPE_CHECKING

import boto3
from anyio import to_thread
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from control_plane.ports import ObjectStorageError

# TODO: install boto3-stubs

if TYPE_CHECKING:
    # Types only, from the types-boto3[s3] dev dependency.
    from types_boto3_s3 import S3Client
    from types_boto3_s3.type_defs import ObjectIdentifierTypeDef

# DeleteObjects accepts at most this many keys per request.
DELETE_BATCH = 1000


def create_s3_client(endpoint: str, region: str, access_key: str, secret_key: str) -> S3Client:
    """A boto3 S3 client for an S3-compatible service at `endpoint`, e.g. http://127.0.0.1:9000.

    boto3 clients are thread-safe, so one client serves every worker thread.
    """
    # Its own session, so nothing is read from ~/.aws or AWS_* environment variables.
    session = boto3.session.Session(
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=region,
    )
    return session.client(
        "s3",
        endpoint_url=endpoint,
        config=Config(
            # Bucket names in the path (http://host/bucket/key): the host name of an
            # S3-compatible service is not set up for virtual-host buckets.
            s3={"addressing_style": "path"},
            # Fail within seconds when the storage is down.
            connect_timeout=5,
            read_timeout=30,
            retries={"mode": "standard", "max_attempts": 2},
            # Recent botocore adds CRC checksums to every request by default. Only send
            # them where S3 requires them, which S3-compatible services all accept.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )


class S3ObjectStorage:
    """ObjectStorage backed by an S3-compatible service (RustFS).

    The boto3 client blocks, so every call runs in a worker thread.
    """

    def __init__(self, client: S3Client) -> None:
        self._client = client

    async def create_bucket(self, name: str) -> None:
        await to_thread.run_sync(self._create_bucket, name)

    async def delete_bucket(self, name: str) -> None:
        await to_thread.run_sync(self._delete_bucket, name)

    def _create_bucket(self, name: str) -> None:
        with _errors():
            if not self._bucket_exists(name):
                self._client.create_bucket(Bucket=name)

    def _delete_bucket(self, name: str) -> None:
        with _errors():
            if not self._bucket_exists(name):
                return
            # A bucket must be empty before it can be deleted, every object version and
            # delete marker included.
            batch: list[ObjectIdentifierTypeDef] = []
            for page in self._client.get_paginator("list_object_versions").paginate(Bucket=name):
                for entry in [*page.get("Versions", []), *page.get("DeleteMarkers", [])]:
                    batch.append({"Key": entry["Key"], "VersionId": entry["VersionId"]})
                    if len(batch) == DELETE_BATCH:
                        self._delete_objects(name, batch)
                        batch = []
            if batch:
                self._delete_objects(name, batch)
            self._client.delete_bucket(Bucket=name)

    def _bucket_exists(self, name: str) -> bool:
        try:
            self._client.head_bucket(Bucket=name)
        except ClientError as exc:
            # HEAD responses have no body, so the error code is the HTTP status.
            if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchBucket"):
                return False
            raise
        return True

    def _delete_objects(self, bucket: str, objects: list[ObjectIdentifierTypeDef]) -> None:
        response = self._client.delete_objects(
            Bucket=bucket, Delete={"Objects": objects, "Quiet": True}
        )
        # Failures come back per object in a 200 response, not as an exception.
        for failure in response.get("Errors", []):
            raise ObjectStorageError(
                f"Could not delete '{failure.get('Key')}' from bucket '{bucket}': "
                f"{failure.get('Message')}"
            )


@contextmanager
def _errors() -> Generator[None]:
    try:
        yield
    except ClientError as exc:
        error = exc.response.get("Error", {})
        code = error.get("Code", "unknown")
        if code == "403":
            # From a HEAD request, which carries no error body to say more.
            raise ObjectStorageError(
                "Object storage denied access (403): check the S3 access key and secret"
            ) from exc
        message = error.get("Message", "no message")
        raise ObjectStorageError(f"Object storage returned {code}: {message}") from exc
    except BotoCoreError as exc:
        raise ObjectStorageError(f"Object storage is unreachable ({type(exc).__name__})") from exc
