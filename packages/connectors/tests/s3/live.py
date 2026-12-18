"""The S3 example's files (`examples/source-s3/compose.yaml`), uploaded into a bucket of their
own on the S3-compatible server at S3_URL (http://<access key>:<secret>@host:port, a key that
may create buckets), and deleted at the end."""

import base64
import os
from collections.abc import Generator
from contextlib import contextmanager
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest

from ternakdata_connectors.base import Options
from ternakdata_connectors.s3.models import S3Settings
from ternakdata_connectors.s3.probe import client_for
from ternakdata_connectors.testing import Live, example_file


@contextmanager
def start() -> Generator[Live]:
    if "S3_URL" not in os.environ:
        pytest.fail("Set S3_URL to an S3-compatible server the tests may create a bucket in")
    url = urlsplit(os.environ["S3_URL"])
    assert url.username and url.password and url.hostname

    settings = S3Settings(
        endpoint_url=f"{url.scheme}://{url.hostname}:{url.port or 80}",
        bucket=f"contract-{uuid4().hex[:8]}",
        access_key_id=unquote(url.username),
    )
    secret = unquote(url.password)
    client = client_for(settings, secret)
    client.create_bucket(Bucket=settings.bucket)
    try:
        for line in example_file("s3", "files").splitlines():
            path, data = line.split()
            client.put_object(Bucket=settings.bucket, Key=path, Body=base64.b64decode(data))
        yield Live(
            settings=settings.model_dump(mode="json"),
            secret=secret,
            wrong_secret="wrong-secret-access-key",
            source={
                "files": [
                    {"name": "invoices", "prefix": "invoices", "glob": "**/*.pdf", "mode": "append"}
                ]
            },
            item="invoices",
            listed="invoices/2026/",
            # The server listens on loopback.
            options=Options(allow_private=True),
        )
    finally:
        listed = client.list_objects_v2(Bucket=settings.bucket)
        for found in listed.get("Contents", []):
            client.delete_object(Bucket=settings.bucket, Key=found["Key"])
        client.delete_bucket(Bucket=settings.bucket)
