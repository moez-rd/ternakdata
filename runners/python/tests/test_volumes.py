"""volume:// through fsspec, against a fake volume signer and a fake S3 in one server."""

import hashlib
import json
import threading
from collections.abc import Iterator
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit
from xml.sax.saxutils import escape

import fsspec
import pandas as pd
import pytest
from python_runner.volumes import SignRefused, VolumeFileSystem

BUCKET = "catalog-lab"
PREFIX = "volumes/0190a1b2/"


class Token:
    def __init__(self, value: str) -> None:
        self.value = value


class Tokens:
    """The run's tokens: a writer's for lab, a reader's for raw."""

    def __init__(self) -> None:
        self.tokens = {"lab": Token("lab-writer"), "raw": Token("raw-reader")}

    def token(self, catalog: str) -> Token:
        if catalog not in self.tokens:
            raise PermissionError(f"The run has no catalog {catalog}")
        return self.tokens[catalog]


class Storage:
    """What the fake server holds and saw."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.signed: list[tuple[str, str]] = []  # (token, method)


@pytest.fixture
def server() -> Iterator[tuple[str, Storage]]:
    storage = Storage()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            if url.path.startswith("/volume-signer/v1/volumes/"):
                self._locate(url.path.removeprefix("/volume-signer/v1/volumes/"))
            elif not self._signed():
                return
            elif "list-type" in parse_qs(url.query):
                self._list(parse_qs(url.query))
            else:
                self._object(send_body=True)

        def do_HEAD(self) -> None:
            if self._signed():
                self._object(send_body=False)

        def do_PUT(self) -> None:
            if self._signed():
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                storage.objects[self._key()] = body
                self._answer(200, b"", {"ETag": f'"{hashlib.md5(body).hexdigest()}"'})

        def do_DELETE(self) -> None:
            if self._signed():
                storage.objects.pop(self._key(), None)
                self._answer(204, b"")

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            token = self.headers["Authorization"].removeprefix("Bearer ")
            storage.signed.append((token, body["method"]))
            if token.endswith("-reader") and body["method"] not in ("GET", "HEAD"):
                self._json(403, {"error": {"message": "A reader's token signs reads only"}})
                return
            self._json(200, {"uri": body["uri"], "headers": {"authorization": [f"signed {token}"]}})

        def _locate(self, volume: str) -> None:
            if volume != "lab/landing/uploads" and volume != "raw/landing/uploads":
                self._json(404, {"error": {"message": "No such volume"}})
                return
            host = f"http://{self.headers['Host']}"
            self._json(
                200, {"bucket": BUCKET, "prefix": PREFIX, "endpoint": host, "region": "local"}
            )

        def _signed(self) -> bool:
            if not self.headers.get("Authorization", "").startswith("signed "):
                self._answer(403, b"unsigned")
                return False
            return True

        def _key(self) -> str:
            return unquote(urlsplit(self.path).path).removeprefix(f"/{BUCKET}/")

        def _object(self, send_body: bool) -> None:
            body = storage.objects.get(self._key())
            if body is None:
                self._answer(404, b"", send_body=send_body)
                return
            headers = {"ETag": '"e"', "Last-Modified": formatdate(usegmt=True)}
            ranged = self.headers.get("Range")
            if ranged and send_body:
                start, end = (int(x or 0) for x in ranged.removeprefix("bytes=").split("-"))
                part = body[start : end + 1]
                headers["Content-Range"] = f"bytes {start}-{start + len(part) - 1}/{len(body)}"
                self._answer(206, part, headers)
                return
            headers["Content-Length-Of"] = str(len(body))
            self._answer(200, body, headers, send_body=send_body)

        def _list(self, query: dict[str, list[str]]) -> None:
            prefix = query.get("prefix", [""])[0]
            delimiter = query.get("delimiter", [""])[0]
            keys, prefixes = [], set()
            for key in sorted(storage.objects):
                if not key.startswith(prefix):
                    continue
                rest = key[len(prefix) :]
                if delimiter and delimiter in rest:
                    prefixes.add(prefix + rest.split(delimiter)[0] + delimiter)
                else:
                    keys.append(key)
            contents = "".join(
                f"<Contents><Key>{escape(k)}</Key><Size>{len(storage.objects[k])}</Size>"
                '<LastModified>2026-12-19T10:00:00.000Z</LastModified><ETag>"e"</ETag>'
                "<StorageClass>STANDARD</StorageClass></Contents>"
                for k in keys
            )
            common = "".join(
                f"<CommonPrefixes><Prefix>{escape(p)}</Prefix></CommonPrefixes>"
                for p in sorted(prefixes)
            )
            xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                f"<Name>{BUCKET}</Name><Prefix>{escape(prefix)}</Prefix>"
                f"<KeyCount>{len(keys) + len(prefixes)}</KeyCount><MaxKeys>1000</MaxKeys>"
                f"<IsTruncated>false</IsTruncated>{contents}{common}</ListBucketResult>"
            )
            self._answer(200, xml.encode(), {"Content-Type": "application/xml"})

        def _json(self, code: int, data: dict[str, Any]) -> None:
            self._answer(code, json.dumps(data).encode(), {"Content-Type": "application/json"})

        def _answer(
            self,
            code: int,
            body: bytes,
            headers: dict[str, str] | None = None,
            send_body: bool = True,
        ) -> None:
            self.send_response(code)
            length = (headers or {}).pop("Content-Length-Of", None) or str(len(body))
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.send_header("Content-Length", length)
            self.end_headers()
            if send_body:
                self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}/volume-signer/", storage
    httpd.shutdown()


@pytest.fixture
def volume(server: tuple[str, Storage]) -> VolumeFileSystem:
    signer, _ = server
    return VolumeFileSystem(signer_uri=signer, tokens=Tokens(), skip_instance_cache=True)


def test_fsspec_finds_the_volume_file_system() -> None:
    assert fsspec.get_filesystem_class("volume") is VolumeFileSystem


def test_pandas_writes_and_reads_a_volume_s_files(server: tuple[str, Storage]) -> None:
    signer, storage = server
    # In a run, the path is enough: these stand in for the run's.
    options = {"signer_uri": signer, "tokens": Tokens()}
    orders = pd.DataFrame({"id": [1, 2], "total": [9.5, 12.0]})

    orders.to_csv(
        "volume://lab/landing/uploads/2026/orders.csv", index=False, storage_options=options
    )
    orders.to_parquet("volume://lab/landing/uploads/2026/orders.parquet", storage_options=options)

    assert pd.read_csv(
        "volume://lab/landing/uploads/2026/orders.csv", storage_options=options
    ).equals(orders)
    assert pd.read_parquet(
        "volume://lab/landing/uploads/2026/orders.parquet", storage_options=options
    ).equals(orders)
    assert sorted(storage.objects) == [
        f"{PREFIX}2026/orders.csv",
        f"{PREFIX}2026/orders.parquet",
    ]
    # Every request was signed with the run token of the volume's catalog.
    assert {token for token, _ in storage.signed} == {"lab-writer"}


def test_listings_show_logical_paths(volume: VolumeFileSystem, server: tuple[str, Storage]) -> None:
    _, storage = server
    storage.objects |= {f"{PREFIX}a.csv": b"x", f"{PREFIX}2026/b.csv": b"yy"}

    assert volume.ls("volume://lab/landing/uploads", detail=False) == [
        "lab/landing/uploads/2026",
        "lab/landing/uploads/a.csv",
    ]
    assert volume.find("volume://lab/landing/uploads/") == [
        "lab/landing/uploads/2026/b.csv",
        "lab/landing/uploads/a.csv",
    ]
    assert volume.info("volume://lab/landing/uploads/2026/b.csv")["size"] == 2
    assert volume.isdir("volume://lab/landing/uploads")
    assert volume.cat("volume://lab/landing/uploads/a.csv") == b"x"
    volume.rm("volume://lab/landing/uploads/a.csv")
    assert not volume.exists("volume://lab/landing/uploads/a.csv")


def test_a_reader_token_reads_but_never_writes(
    volume: VolumeFileSystem, server: tuple[str, Storage]
) -> None:
    _, storage = server
    storage.objects[f"{PREFIX}a.csv"] = b"x"

    assert volume.cat("volume://raw/landing/uploads/a.csv") == b"x"
    with pytest.raises(SignRefused, match="signs reads only"):
        volume.pipe("volume://raw/landing/uploads/b.csv", b"y")


@pytest.mark.parametrize(
    ("path", "error", "message"),
    [
        ("volume://lab/landing", ValueError, "names no volume"),
        ("volume://prod/landing/uploads/a.csv", PermissionError, "no catalog prod"),
        ("volume://lab/landing/missing/a.csv", FileNotFoundError, "lab/landing/missing"),
        ("volume://lab/landing/uploads/none.csv", FileNotFoundError, "uploads/none.csv"),
    ],
)
def test_wrong_paths_say_what_is_wrong(
    volume: VolumeFileSystem, path: str, error: type[Exception], message: str
) -> None:
    with pytest.raises(error, match=message):
        volume.info(path)
