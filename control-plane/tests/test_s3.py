import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from control_plane.ports import ObjectStorageUnreachableError, StoredFileError
from control_plane.s3.client import S3ObjectStorage, create_s3_client, prefix_policy
from tests.test_s3_setup import LIVE, live

pytestmark = pytest.mark.anyio


class FakeSts:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def assume_role(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return {
            "Credentials": {
                "AccessKeyId": "temporary",
                "SecretAccessKey": "temporary-secret",
                "SessionToken": "temporary-session",
                "Expiration": datetime(2026, 1, 1, tzinfo=UTC),
            }
        }


def test_prefix_policy_reaches_only_the_prefix() -> None:
    assert prefix_policy("lab", "shop_raw") == {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": ["s3:*"],
                "Resource": ["arn:aws:s3:::lab/shop_raw", "arn:aws:s3:::lab/shop_raw/*"],
            },
            {
                "Effect": "Allow",
                "Action": ["s3:ListBucket"],
                "Resource": ["arn:aws:s3:::lab"],
                "Condition": {"StringLike": {"s3:prefix": ["shop_raw", "shop_raw/*"]}},
            },
            {
                "Effect": "Allow",
                "Action": ["s3:GetBucketLocation"],
                "Resource": ["arn:aws:s3:::lab"],
            },
        ],
    }


@pytest.mark.parametrize(
    ("lifetime", "seconds"),
    [
        (timedelta(hours=1), 3600),
        # RustFS's range: 15 minutes to 12 hours.
        (timedelta(minutes=1), 900),
        (timedelta(days=1), 43200),
    ],
)
async def test_keys_for_a_prefix(lifetime: timedelta, seconds: int) -> None:
    sts = FakeSts()
    storage = S3ObjectStorage(client=None, sts=sts)  # ty: ignore[invalid-argument-type]

    keys = await storage.keys_for("lab", "shop_raw", lifetime)

    [call] = sts.calls
    assert call["DurationSeconds"] == seconds
    assert json.loads(call["Policy"]) == prefix_policy("lab", "shop_raw")
    assert (keys.access_key, keys.secret_key, keys.session_token) == (
        "temporary",
        "temporary-secret",
        "temporary-session",
    )
    assert keys.expires_at == datetime(2026, 1, 1, tzinfo=UTC)
    assert "temporary-secret" not in repr(keys) and "temporary-session" not in repr(keys)


@live
async def test_files_by_their_location() -> None:
    keys = str(LIVE["ACCESS_KEY"]), str(LIVE["SECRET_KEY"])
    client = create_s3_client(str(LIVE["URL"]), "us-east-1", *keys)
    storage = S3ObjectStorage(client, sts=None)  # ty: ignore[invalid-argument-type]
    bucket = f"ternakdata-test-{uuid.uuid4().hex[:12]}"
    bodies = {"0.parquet": b"rows", "empty.parquet": b"", "1.parquet": b"x" * 2_000_000}
    # A partition's folder, as Iceberg names it: the location is the key as it is.
    files = {f"orders/region=a%2Fb c#d?e/{name}": body for name, body in bodies.items()}
    locations = [f"s3://{bucket}/{key}" for key in files]
    client.create_bucket(Bucket=bucket)
    try:
        for key, body in files.items():
            client.put_object(Bucket=bucket, Key=key, Body=body)

        assert [await storage.read_file(location) for location in locations] == [*files.values()]
        await storage.check_files(locations)
        for missing in (f"s3://{bucket}/orders/no.avro", f"s3://{bucket}-no/a.avro"):
            with pytest.raises(StoredFileError, match="is missing") as raised:
                await storage.check_files([*locations, missing])
            assert raised.value.location == missing
        with pytest.raises(StoredFileError, match="not in the object storage"):
            await storage.read_file("file:///tmp/a.avro")
    finally:
        for key in files:
            client.delete_object(Bucket=bucket, Key=key)
        client.delete_bucket(Bucket=bucket)


async def test_storage_that_does_not_answer_is_not_a_missing_file() -> None:
    client = create_s3_client("http://127.0.0.1:9", "us-east-1", "key", "secret")
    storage = S3ObjectStorage(client, sts=None)  # ty: ignore[invalid-argument-type]

    with pytest.raises(ObjectStorageUnreachableError):
        await storage.check_files(["s3://ternakdata-1/orders/0.parquet"])
