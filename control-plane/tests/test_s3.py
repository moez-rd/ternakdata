import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from control_plane.s3.client import S3ObjectStorage, prefix_policy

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
