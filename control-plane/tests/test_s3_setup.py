import json
import os
import uuid
from collections.abc import Generator

import httpx
import pytest
from botocore.exceptions import ClientError
from types_boto3_s3 import S3Client

from control_plane.s3.client import create_s3_client, create_sts_client
from control_plane.s3.setup import POLICY_NAME, RustfsAdmin, control_plane_policy, set_up


def test_the_policy_reaches_only_catalog_buckets_and_no_policy_or_admin_action() -> None:
    statements = control_plane_policy("ternakdata-")["Statement"]
    actions = [action for statement in statements for action in statement["Action"]]
    resources = [resource for statement in statements for resource in statement["Resource"]]

    assert "s3:*" not in actions
    assert not [action for action in actions if "Policy" in action or "admin:" in action]
    assert sorted(set(resources)) == [
        "*",
        "arn:aws:s3:::ternakdata-*",
        "arn:aws:s3:::ternakdata-*/*",
    ]
    # "*" only for AssumeRole, which RustFS checks against the user's policy.
    assert [s["Action"] for s in statements if s["Resource"] == ["*"]] == [["sts:AssumeRole"]]


def test_set_up_writes_the_policy_then_the_user_then_binds_them() -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200)

    with httpx.Client(
        base_url="http://rustfs:9000", transport=httpx.MockTransport(handler)
    ) as http:
        set_up(RustfsAdmin(http, "us-east-1", "root", "root-secret"), "cp", "cp-secret")

    assert [(r.method, r.url.path, dict(r.url.params)) for r in sent] == [
        ("PUT", "/rustfs/admin/v3/add-canned-policy", {"name": POLICY_NAME}),
        ("PUT", "/rustfs/admin/v3/add-user", {"accessKey": "cp"}),
        (
            "PUT",
            "/rustfs/admin/v3/set-user-or-group-policy",
            {"policyName": POLICY_NAME, "userOrGroup": "cp", "isGroup": "false"},
        ),
    ]
    assert json.loads(sent[0].content) == control_plane_policy()
    assert json.loads(sent[1].content) == {"secretKey": "cp-secret", "status": "enabled"}
    assert all(r.headers["Authorization"].startswith("AWS4-HMAC-SHA256 ") for r in sent)


def test_a_refused_call_fails_the_set_up() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(403, text="Access Denied"))
    with (
        httpx.Client(base_url="http://rustfs:9000", transport=transport) as http,
        pytest.raises(RuntimeError, match="403"),
    ):
        set_up(RustfsAdmin(http, "us-east-1", "root", "root-secret"), "cp", "cp-secret")


# Against a real RustFS, with its root key, e.g. the stack's:
#   TEST_RUSTFS_URL=http://127.0.0.1:9000 TEST_RUSTFS_ACCESS_KEY=… TEST_RUSTFS_SECRET_KEY=…
LIVE = {name: os.environ.get(f"TEST_RUSTFS_{name}") for name in ("URL", "ACCESS_KEY", "SECRET_KEY")}
live = pytest.mark.skipif(not all(LIVE.values()), reason="TEST_RUSTFS_* is not set")


def _s3(access_key: str, secret_key: str) -> S3Client:
    return create_s3_client(str(LIVE["URL"]), "us-east-1", access_key, secret_key)


@pytest.fixture
def control_plane_key() -> Generator[tuple[str, str]]:
    """A user made as rustfs-setup makes it, removed afterwards."""
    name, secret = f"td-test-{uuid.uuid4().hex[:8]}", uuid.uuid4().hex
    with httpx.Client(base_url=str(LIVE["URL"]), timeout=10) as http:
        admin = RustfsAdmin(http, "us-east-1", str(LIVE["ACCESS_KEY"]), str(LIVE["SECRET_KEY"]))
        set_up(admin, name, secret)
        yield name, secret
        admin._send("DELETE", "remove-user", {"accessKey": name})  # noqa: SLF001


@live
def test_the_control_plane_key_works_on_catalog_buckets_only(
    control_plane_key: tuple[str, str],
) -> None:
    s3 = _s3(*control_plane_key)
    root = _s3(str(LIVE["ACCESS_KEY"]), str(LIVE["SECRET_KEY"]))
    suffix = uuid.uuid4().hex[:8]
    inside, outside = f"ternakdata-test-{suffix}", f"other-test-{suffix}"
    root.create_bucket(Bucket=outside)
    try:
        s3.create_bucket(Bucket=inside)
        s3.put_object(Bucket=inside, Key="a/b.txt", Body=b"hi")
        assert s3.get_object(Bucket=inside, Key="a/b.txt")["Body"].read() == b"hi"

        refused = [
            lambda: s3.create_bucket(Bucket=f"other-new-{suffix}"),
            lambda: s3.get_object(Bucket=outside, Key="a"),
            lambda: s3.put_object(Bucket=outside, Key="a", Body=b"x"),
            lambda: s3.list_objects_v2(Bucket=outside),
            lambda: s3.delete_bucket(Bucket=outside),
            lambda: s3.put_bucket_policy(Bucket=inside, Policy=_public_read(inside)),
            lambda: s3.put_bucket_versioning(
                Bucket=inside, VersioningConfiguration={"Status": "Suspended"}
            ),
        ]
        for call in refused:
            with pytest.raises(ClientError, match="AccessDenied"):
                call()

        # Per-run storage keys still come from this user.
        sts = create_sts_client(str(LIVE["URL"]), "us-east-1", *control_plane_key)
        assert sts.assume_role(
            RoleArn="arn:aws:iam::000000000000:role/ternakdata-run",
            RoleSessionName="ternakdata-run",
            DurationSeconds=900,
        )["Credentials"]["AccessKeyId"]

        s3.delete_object(Bucket=inside, Key="a/b.txt")
        s3.delete_bucket(Bucket=inside)
    finally:
        root.delete_bucket(Bucket=outside)


@live
def test_the_control_plane_key_cannot_change_users_or_policies(
    control_plane_key: tuple[str, str],
) -> None:
    with httpx.Client(base_url=str(LIVE["URL"]), timeout=10) as http:
        admin = RustfsAdmin(http, "us-east-1", *control_plane_key)
        for call in [
            lambda: admin.put_policy("td-test-evil", {"Version": "2012-10-17", "Statement": []}),
            lambda: admin.put_user("td-test-evil", uuid.uuid4().hex),
            lambda: admin.set_user_policy(control_plane_key[0], "consoleAdmin"),
        ]:
            with pytest.raises(RuntimeError, match="403"):
                call()


def _public_read(bucket: str) -> str:
    return json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": "*",
                    "Action": "s3:GetObject",
                    "Resource": f"arn:aws:s3:::{bucket}/*",
                }
            ],
        }
    )
