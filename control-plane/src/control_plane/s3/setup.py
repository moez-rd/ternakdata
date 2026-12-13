"""Creates the control plane's own RustFS user, limited to the catalog buckets.

Run once per start by compose's `rustfs-setup`, the only service besides RustFS that holds
the root key: `python -m control_plane.s3.setup`. Running it again updates the policy and
the secret, so a changed `.env` takes effect.

Reads S3_ENDPOINT, S3_REGION, RUSTFS_ACCESS_KEY and RUSTFS_SECRET_KEY (root), and
S3_ACCESS_KEY and S3_SECRET_KEY (the user to create).
"""

import hashlib
import json
import os
import sys
from typing import Any
from urllib.parse import urlencode

import httpx
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials

from control_plane.catalogs.models import BUCKET_PREFIX

POLICY_NAME = "ternakdata-control-plane"
ADMIN_PATH = "/rustfs/admin/v3"


def control_plane_policy(prefix: str = BUCKET_PREFIX) -> dict[str, Any]:
    """What the control plane, and Lakekeeper with the same key, may do: create, empty and
    delete catalog buckets and read and write their objects. Nothing else: no other bucket,
    no bucket policy or setting, no admin operation.

    Run storage keys (AssumeRole) are this policy intersected with a narrower one, so the
    object actions also bound what a run can do.
    """
    buckets = f"arn:aws:s3:::{prefix}*"
    return {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": [
                    "s3:CreateBucket",
                    "s3:DeleteBucket",
                    "s3:GetBucketLocation",
                    "s3:ListBucket",
                    "s3:ListBucketVersions",
                    "s3:ListBucketMultipartUploads",
                ],
                "Resource": [buckets],
            },
            {
                "Effect": "Allow",
                "Action": [
                    "s3:GetObject",
                    "s3:GetObjectVersion",
                    "s3:PutObject",
                    "s3:DeleteObject",
                    "s3:DeleteObjectVersion",
                    "s3:AbortMultipartUpload",
                    "s3:ListMultipartUploadParts",
                ],
                "Resource": [f"{buckets}/*"],
            },
            {
                # Per-run storage keys.
                "Effect": "Allow",
                "Action": ["sts:AssumeRole"],
                "Resource": ["*"],
            },
        ],
    }


class RustfsAdmin:
    """RustFS's admin API, signed with SigV4 like S3 requests."""

    def __init__(self, http: httpx.Client, region: str, access_key: str, secret_key: str):
        self._http = http
        self._region = region
        self._credentials = Credentials(access_key, secret_key)

    def put_policy(self, name: str, policy: dict[str, Any]) -> None:
        self._send("PUT", "add-canned-policy", {"name": name}, policy)

    def put_user(self, access_key: str, secret_key: str) -> None:
        self._send(
            "PUT",
            "add-user",
            {"accessKey": access_key},
            {"secretKey": secret_key, "status": "enabled"},
        )

    def set_user_policy(self, user: str, policy: str) -> None:
        """Replaces the user's policies with this one."""
        params = {"policyName": policy, "userOrGroup": user, "isGroup": "false"}
        self._send("PUT", "set-user-or-group-policy", params)

    def _send(self, method: str, action: str, params: dict[str, str], body: object = None) -> None:
        content = b"" if body is None else json.dumps(body).encode()
        url = f"{str(self._http.base_url).rstrip('/')}{ADMIN_PATH}/{action}?{urlencode(params)}"
        request = AWSRequest(method=method, url=url, data=content)
        request.headers["x-amz-content-sha256"] = hashlib.sha256(content).hexdigest()
        SigV4Auth(self._credentials, "s3", self._region).add_auth(request)
        response = self._http.request(
            method, url, content=content, headers=dict(request.headers.items())
        )
        if response.status_code != httpx.codes.OK:
            raise RuntimeError(
                f"RustFS {action} failed ({response.status_code}): {response.text[:300]}"
            )


def set_up(admin: RustfsAdmin, access_key: str, secret_key: str) -> None:
    admin.put_policy(POLICY_NAME, control_plane_policy())
    admin.put_user(access_key, secret_key)
    admin.set_user_policy(access_key, POLICY_NAME)


def main() -> None:
    env = os.environ
    root, user = env["RUSTFS_ACCESS_KEY"], env["S3_ACCESS_KEY"]
    if user == root:
        sys.exit("S3_ACCESS_KEY must not be RustFS's root key: set CONTROL_PLANE_S3_ACCESS_KEY")
    with httpx.Client(base_url=env["S3_ENDPOINT"], timeout=10) as http:
        admin = RustfsAdmin(http, env.get("S3_REGION", "us-east-1"), root, env["RUSTFS_SECRET_KEY"])
        set_up(admin, user, env["S3_SECRET_KEY"])
    print(f"RustFS user '{user}' limited to buckets {BUCKET_PREFIX}*")


if __name__ == "__main__":
    main()
