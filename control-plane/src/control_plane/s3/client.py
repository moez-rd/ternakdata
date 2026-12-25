import json
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from datetime import timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID

import boto3
from anyio import to_thread
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from control_plane.ports import (
    ObjectStorageError,
    ObjectStorageUnreachableError,
    RunOutputNotFoundError,
    StorageKeys,
    StoredFileError,
)

if TYPE_CHECKING:
    # Types only, from the types-boto3[s3] dev dependency.
    from types_boto3_s3 import S3Client
    from types_boto3_s3.type_defs import ObjectIdentifierTypeDef
    from types_boto3_sts import STSClient

# DeleteObjects accepts at most this many keys per request.
DELETE_BATCH = 1000
# The lifetimes RustFS's AssumeRole accepts; it clamps others to this range.
SHORTEST_KEYS = timedelta(minutes=15)
LONGEST_KEYS = timedelta(hours=12)
# RustFS ignores the role, but boto3 requires an ARN of at least 20 characters.
ROLE_ARN = "arn:aws:iam::000000000000:role/ternakdata-run"
NOTEBOOK_TYPE = "application/x-ipynb+json"


def create_s3_client(endpoint: str, region: str, access_key: str, secret_key: str) -> S3Client:
    """A boto3 S3 client for an S3-compatible service at `endpoint`, e.g. http://127.0.0.1:9000.

    boto3 clients are thread-safe, so one client serves every worker thread.
    """
    return _session(region, access_key, secret_key).client(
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


def create_sts_client(endpoint: str, region: str, access_key: str, secret_key: str) -> STSClient:
    """A boto3 STS client for the same service: RustFS serves STS on its S3 endpoint."""
    return _session(region, access_key, secret_key).client(
        "sts",
        endpoint_url=endpoint,
        config=Config(connect_timeout=5, read_timeout=30, retries={"max_attempts": 2}),
    )


def _session(region: str, access_key: str, secret_key: str) -> boto3.session.Session:
    # Its own session, so nothing is read from ~/.aws or AWS_* environment variables.
    return boto3.session.Session(
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=region,
    )


def prefix_policy(bucket: str, prefix: str) -> dict[str, Any]:
    """An IAM policy that reaches only the objects under `prefix/` in `bucket`."""
    return {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": ["s3:*"],
                # The bare prefix too: fsspec looks it up as a key before listing it.
                "Resource": [
                    f"arn:aws:s3:::{bucket}/{prefix}",
                    f"arn:aws:s3:::{bucket}/{prefix}/*",
                ],
            },
            {
                "Effect": "Allow",
                "Action": ["s3:ListBucket"],
                "Resource": [f"arn:aws:s3:::{bucket}"],
                "Condition": {"StringLike": {"s3:prefix": [prefix, f"{prefix}/*"]}},
            },
            {
                # fsspec checks that the bucket exists before writing, or tries to create it.
                "Effect": "Allow",
                "Action": ["s3:GetBucketLocation"],
                "Resource": [f"arn:aws:s3:::{bucket}"],
            },
        ],
    }


class S3ObjectStorage:
    """ObjectStorage backed by an S3-compatible service (RustFS).

    The boto3 client blocks, so every call runs in a worker thread.
    """

    def __init__(self, client: S3Client, sts: STSClient) -> None:
        self._client = client
        self._sts = sts

    async def create_bucket(self, name: str) -> None:
        await to_thread.run_sync(self._create_bucket, name)

    async def delete_bucket(self, name: str) -> None:
        await to_thread.run_sync(self._delete_bucket, name)

    async def keys_for(self, bucket: str, prefix: str, lifetime: timedelta) -> StorageKeys:
        return await to_thread.run_sync(self._keys_for, bucket, prefix, lifetime)

    def _keys_for(self, bucket: str, prefix: str, lifetime: timedelta) -> StorageKeys:
        seconds = max(SHORTEST_KEYS, min(LONGEST_KEYS, lifetime)).total_seconds()
        with _errors():
            credentials = self._sts.assume_role(
                RoleArn=ROLE_ARN,
                RoleSessionName="ternakdata-run",
                DurationSeconds=int(seconds),
                Policy=json.dumps(prefix_policy(bucket, prefix)),
            )["Credentials"]
        return StorageKeys(
            access_key=credentials["AccessKeyId"],
            secret_key=credentials["SecretAccessKey"],
            session_token=credentials["SessionToken"],
            expires_at=credentials["Expiration"],
        )

    async def read_file(self, location: str) -> bytes:
        return await to_thread.run_sync(self._read_file, location)

    async def check_files(self, locations: Sequence[str]) -> None:
        await to_thread.run_sync(self._check_files, locations)

    def _read_file(self, location: str, byte_range: str = "bytes=0-") -> bytes:
        # As Iceberg writes locations: the key is not encoded.
        scheme, _, path = location.partition("://")
        bucket, _, key = path.partition("/")
        if scheme not in ("s3", "s3a") or not key:
            raise StoredFileError(location, "is not in the object storage")
        with _errors():
            try:
                body = self._client.get_object(Bucket=bucket, Key=key, Range=byte_range)["Body"]
            except ClientError as exc:
                code = exc.response.get("Error", {}).get("Code")
                if code == "InvalidRange":  # it is there, and empty
                    return b""
                if code in ("NoSuchKey", "NoSuchBucket"):
                    raise StoredFileError(location, "is missing") from None
                raise StoredFileError(
                    location, f"cannot be read (object storage returned {code})"
                ) from exc
            try:
                return body.read()
            except BotoCoreError as exc:  # it broke off
                raise StoredFileError(location, f"cannot be read ({type(exc).__name__})") from exc

    def _check_files(self, locations: Sequence[str]) -> None:
        for location in locations:
            # Its first byte: RustFS lists a file, and answers a HEAD request for it, also when
            # only its description is left on the disk.
            self._read_file(location, "bytes=0-0")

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
                        _delete_objects(self._client, name, batch)
                        batch = []
            if batch:
                _delete_objects(self._client, name, batch)
            self._client.delete_bucket(Bucket=name)

    def _bucket_exists(self, name: str) -> bool:
        return _bucket_exists(self._client, name)


class S3RunOutputStorage:
    """RunOutputStorage in one bucket of its own, `bucket`, apart from the catalogs': the
    output of a run of target T is under T/<run id>/."""

    def __init__(self, client: S3Client, bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    async def prepare(self) -> None:
        await to_thread.run_sync(self._prepare)

    async def put(self, target_id: UUID, run_id: UUID, body: bytes) -> None:
        await to_thread.run_sync(self._put, _output_key(target_id, run_id), body)

    async def get(self, target_id: UUID, run_id: UUID) -> bytes:
        return await to_thread.run_sync(self._get, _output_key(target_id, run_id))

    async def delete_target(self, target_id: UUID) -> None:
        await to_thread.run_sync(self._delete_prefix, f"{target_id}/")

    def _prepare(self) -> None:
        with _errors():
            if not _bucket_exists(self._client, self._bucket):
                self._client.create_bucket(Bucket=self._bucket)

    def _put(self, key: str, body: bytes) -> None:
        with _errors():
            self._client.put_object(
                Bucket=self._bucket, Key=key, Body=body, ContentType=NOTEBOOK_TYPE
            )

    def _get(self, key: str) -> bytes:
        with _errors():
            try:
                return self._client.get_object(Bucket=self._bucket, Key=key)["Body"].read()
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey"):
                    raise RunOutputNotFoundError("The run kept no output") from None
                raise

    def _delete_prefix(self, prefix: str) -> None:
        with _errors():
            batch: list[ObjectIdentifierTypeDef] = []
            pages = self._client.get_paginator("list_objects_v2").paginate(
                Bucket=self._bucket, Prefix=prefix
            )
            for page in pages:
                for entry in page.get("Contents", []):
                    batch.append({"Key": entry["Key"]})
                    if len(batch) == DELETE_BATCH:
                        _delete_objects(self._client, self._bucket, batch)
                        batch = []
            if batch:
                _delete_objects(self._client, self._bucket, batch)


def _output_key(target_id: UUID, run_id: UUID) -> str:
    return f"{target_id}/{run_id}/notebook.ipynb"


def _bucket_exists(client: S3Client, name: str) -> bool:
    try:
        client.head_bucket(Bucket=name)
    except ClientError as exc:
        # HEAD responses have no body, so the error code is the HTTP status.
        if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchBucket"):
            return False
        raise
    return True


def _delete_objects(client: S3Client, bucket: str, objects: list[ObjectIdentifierTypeDef]) -> None:
    response = client.delete_objects(Bucket=bucket, Delete={"Objects": objects, "Quiet": True})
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
        raise ObjectStorageUnreachableError(
            f"Object storage is unreachable ({type(exc).__name__})"
        ) from exc
