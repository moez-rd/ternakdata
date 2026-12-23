import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from dlt.common.libs.pyiceberg import get_catalog
from pydantic import SecretStr
from pyiceberg.exceptions import ForbiddenError, NamespaceAlreadyExistsError
from requests import HTTPError

from dlt_runner.ingest import _configure_dlt
from dlt_runner.spec import RunAuth, TableTarget
from dlt_runner.tokens import renewing
from tests.test_tokens import jwt


@pytest.fixture
def lakekeeper() -> Iterator[tuple[list[str], str]]:
    """A catalog server with namespace shop_raw, for an account that may create none. Its
    requests, and its address."""
    requests: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def answer(self) -> None:
            path = self.path.partition("?")[0]
            requests.append(f"{self.command} {path}")
            if path == "/v1/config":
                self.send(200, {"defaults": {}, "overrides": {}})
            elif self.command == "POST":
                self.rfile.read(int(self.headers["Content-Length"]))
                error = {"message": "forbidden", "type": "ForbiddenException", "code": 403}
                self.send(403, {"error": error})
            elif path.endswith("/namespaces/shop_raw"):
                self.send(200, {"namespace": ["shop_raw"], "properties": {}})
            else:
                error = {"message": "none", "type": "NoSuchNamespaceException", "code": 404}
                self.send(404, {"error": error})

        do_GET = do_HEAD = do_POST = answer

        def send(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield requests, f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_a_namespace_that_exists_is_not_created(lakekeeper: tuple[list[str], str]) -> None:
    requests, url = lakekeeper
    target = TableTarget.model_validate(
        {
            "kind": "tables",
            "catalog_uri": url,
            "warehouse": "p/lab",
            "namespace": "shop_raw",
            "bucket": "b",
            "storage": {
                "endpoint": "http://rustfs:9000",
                "region": "us-east-1",
                "access_key": "k",
                "secret_key": "s",
                "session_token": "t",
            },
        }
    )
    with renewing(RunAuth(token=SecretStr(jwt(0, 3600)), exchange_url=url)):
        _configure_dlt(target)
        catalog = get_catalog()  # as dlt opens it
        with pytest.raises(NamespaceAlreadyExistsError):
            catalog.create_namespace("shop_raw")
        assert not any(request.startswith("POST") for request in requests)
        # Another one is created, if the catalog server lets it.
        with pytest.raises((ForbiddenError, HTTPError)):
            catalog.create_namespace("other")
        assert requests[-1] == "POST /v1/namespaces"
