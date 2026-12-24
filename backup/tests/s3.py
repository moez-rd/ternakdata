"""What the tests of S3 storage need: the storage itself (compose.yaml), and a connection to it
that can be cut."""

import hashlib
import json
import re
import socket
import threading
import urllib.request
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import botocore.session
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.config import Config
from botocore.credentials import Credentials

from tests.conftest import Platform

ENDPOINT = "http://s3:9000"
ROOT = ("test-root", "test-root-secret")
FOLDER = "backups/ternak data"


def policy(bucket: str, folder: str) -> dict:
    """The least rights, as the docs give them, for this bucket and folder."""
    docs = Path("/docs/backup.md").read_text(encoding="utf-8")
    found = re.search(r"```json\n(.*?)```", docs, re.DOTALL)
    assert found is not None
    text = (
        found[1]
        .replace("my-backups", bucket)
        .replace("ternakdata/*", f"{folder}/*" if folder else "*")
    )
    assert f'"arn:aws:s3:::{bucket}/{folder}' in text
    return json.loads(text)


class Bucket:
    """A new bucket, and a key of its own with no more than the least rights."""

    def __init__(self, folder: str = FOLDER) -> None:
        self.name = f"test-{uuid.uuid4().hex[:12]}"
        self.folder = folder
        self.key = (f"key-{uuid.uuid4().hex[:12]}", f"secret-{uuid.uuid4().hex}")
        self.root = botocore.session.Session().create_client(
            "s3",
            endpoint_url=ENDPOINT,
            region_name="us-east-1",
            aws_access_key_id=ROOT[0],
            aws_secret_access_key=ROOT[1],
            config=Config(s3={"addressing_style": "path"}),
        )
        self.root.create_bucket(Bucket=self.name)
        _admin(
            "add-user",
            {"accessKey": self.key[0]},
            {"secretKey": self.key[1], "status": "enabled"},
        )
        self.allow(policy(self.name, folder))

    def allow(self, rights: dict) -> None:
        """Replaces the rights of the key."""
        name = self.key[0]
        _admin("add-canned-policy", {"name": name}, rights)
        _admin(
            "set-user-or-group-policy",
            {"policyName": name, "userOrGroup": name, "isGroup": "false"},
        )

    def use(self, platform: Platform, endpoint: str = ENDPOINT) -> None:
        """Makes it the backup destination of the platform."""
        place = "/".join(filter(None, [self.name, self.folder]))
        platform.destination = f"{endpoint}/{place}"
        platform.repository = f"s3:{ENDPOINT}/{place.replace(' ', '%20')}"
        platform.env |= {
            "BACKUP_FOLDER": "",
            "BACKUP_S3_ENDPOINT": endpoint,
            "BACKUP_S3_BUCKET": self.name,
            "BACKUP_S3_FOLDER": self.folder,
            "AWS_ACCESS_KEY_ID": self.key[0],
            "AWS_SECRET_ACCESS_KEY": self.key[1],
        }

    def contents(self) -> dict[str, int]:
        """The size of every object."""
        pages = self.root.get_paginator("list_objects_v2").paginate(Bucket=self.name)
        return {entry["Key"]: entry["Size"] for page in pages for entry in page.get("Contents", [])}

    def put(self, key: str, content: bytes) -> None:
        self.root.put_object(Bucket=self.name, Key=key, Body=content)

    def empty(self) -> None:
        for key in self.contents():
            self.root.delete_object(Bucket=self.name, Key=key)


def buckets() -> set[str]:
    return {bucket["Name"] for bucket in Bucket().root.list_buckets()["Buckets"]}


def _admin(action: str, params: dict[str, str], body: object = None) -> None:
    """RustFS's admin API, signed as S3 requests are."""
    content = b"" if body is None else json.dumps(body).encode()
    url = f"{ENDPOINT}/rustfs/admin/v3/{action}?{urlencode(params)}"
    signed = AWSRequest(method="PUT", url=url, data=content)
    signed.headers["x-amz-content-sha256"] = hashlib.sha256(content).hexdigest()
    SigV4Auth(Credentials(*ROOT), "s3", "us-east-1").add_auth(signed)
    request = urllib.request.Request(
        url, data=content, headers=dict(signed.headers.items()), method="PUT"
    )
    urllib.request.urlopen(request, timeout=10).close()


class Line:
    """A connection to the storage that can be cut, and put back."""

    def __init__(self) -> None:
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.endpoint = f"http://127.0.0.1:{self._listener.getsockname()[1]}"
        self._open: list[socket.socket] = []
        # How many more bytes reach the storage before the line is cut. None: it holds.
        self._left: int | None = None
        self._lock = threading.Lock()
        threading.Thread(target=self._accept, daemon=True).start()

    @property
    def is_cut(self) -> bool:
        return self._left == 0

    def cut(self, after: int = 0) -> None:
        """Cuts it once so many more bytes went to the storage."""
        with self._lock:
            self._left = after
            if after == 0:
                self._drop()

    def mend(self) -> None:
        with self._lock:
            self._left = None

    def close(self) -> None:
        self.cut()
        self._listener.close()

    def _drop(self) -> None:
        for end in self._open:
            # Wakes the thread that reads it, which `close` alone does not.
            with _quiet():
                end.shutdown(socket.SHUT_RDWR)
            end.close()
        self._open.clear()

    def _accept(self) -> None:
        with _quiet():
            while True:
                client, _ = self._listener.accept()
                with self._lock:
                    if self.is_cut:
                        client.close()
                        continue
                    url = urlsplit(ENDPOINT)
                    storage = socket.create_connection((url.hostname, url.port))
                    self._open += [client, storage]
                for ends in ((client, storage), (storage, client)):
                    threading.Thread(target=self._copy, args=(*ends, storage), daemon=True).start()

    def _copy(self, source: socket.socket, target: socket.socket, storage: socket.socket) -> None:
        with _quiet():
            while data := source.recv(65536):
                if target is storage:
                    with self._lock:
                        if self._left is not None:
                            data = data[: self._left]
                            self._left -= len(data)
                            if self.is_cut:
                                self._drop()
                                return
                target.sendall(data)
            target.shutdown(socket.SHUT_WR)


@contextmanager
def _quiet() -> Generator[None]:
    try:
        yield
    except OSError:
        pass
