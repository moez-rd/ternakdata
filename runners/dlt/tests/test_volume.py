import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from botocore.awsrequest import AWSRequest

from dlt_runner.volume import Copy, RemoteSigner, SignRefused, up_to_date

NOW = datetime(2026, 12, 19, 10, tzinfo=UTC)


def file(etag: str = "abc", size: int = 10, modified_at: datetime = NOW) -> dict[str, Any]:
    return {"etag": etag, "size_in_bytes": size, "modification_date": modified_at}


@pytest.mark.parametrize(
    ("copy", "fresh"),
    [
        (None, False),
        # The same bytes, whenever written.
        (Copy("abc", 10, NOW - timedelta(days=1)), True),
        # Written after the file changed, of its size: a copy of a file uploaded in parts.
        (Copy("other-2", 10, NOW + timedelta(seconds=1)), True),
        (Copy("other-2", 10, NOW), True),
        # The file changed after its copy was written, or the sizes differ.
        (Copy("other", 10, NOW - timedelta(seconds=1)), False),
        (Copy("other", 11, NOW + timedelta(days=1)), False),
    ],
)
def test_only_new_and_changed_files_are_copied(copy: Copy | None, fresh: bool) -> None:
    assert up_to_date(copy, file()) is fresh


class Token:
    value = "run-token"


@pytest.fixture
def signer() -> Iterator[tuple[str, list[dict[str, Any]]]]:
    seen: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append({"path": self.path, "auth": self.headers["Authorization"], **body})
            if "other-bucket" in body["uri"]:
                answer = {"error": {"message": "Not a bucket of the run's catalog"}}
                code = 403
            else:
                answer = {
                    "uri": body["uri"],
                    "headers": {"authorization": ["AWS4-HMAC-SHA256 signed"], "x-amz-date": ["d"]},
                }
                code = 200
            data = json.dumps(answer).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/volume-signer/", seen
    server.shutdown()


def request(uri: str) -> AWSRequest:
    sent = AWSRequest(method="PUT", url=uri, headers={"Content-Type": "application/pdf"})
    sent.context["client_region"] = "us-east-1"
    return sent


def test_each_request_is_signed_by_the_volume_signer(
    signer: tuple[str, list[dict[str, Any]]],
) -> None:
    uri, seen = signer
    sent = request("http://rustfs:9000/bucket/volumes/v/a.pdf")

    RemoteSigner(uri, Token())(sent)

    assert sent.headers["authorization"] == "AWS4-HMAC-SHA256 signed"
    assert seen == [
        {
            "path": "/volume-signer/v1/aws/s3/sign",
            "auth": "Bearer run-token",
            "method": "PUT",
            "region": "us-east-1",
            "uri": "http://rustfs:9000/bucket/volumes/v/a.pdf",
            "headers": {"Content-Type": ["application/pdf"]},
        }
    ]


def test_a_refusal_says_why(signer: tuple[str, list[dict[str, Any]]]) -> None:
    uri, _ = signer

    with pytest.raises(SignRefused, match="HTTP 403.*Not a bucket of the run's catalog"):
        RemoteSigner(uri, Token())(request("http://rustfs:9000/other-bucket/a"))
