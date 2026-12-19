import base64
import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs

import pytest
from pydantic import SecretStr
from python_runner.spec import CatalogAuth
from python_runner.tokens import RenewalRefused, RunToken, renewing


def jwt(subject: str, serial: int, lifetime: float) -> str:
    """An unsigned JWT: the runner reads exp and iat, the catalog server checks the rest."""
    now = time.time()
    claims = {"sub": subject, "serial": serial, "iat": now, "exp": now + lifetime}
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"e30.{payload}.signature"


def claims(token: str) -> dict[str, Any]:
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


class Exchange:
    """The control plane's token exchange: renews while the run runs."""

    def __init__(self) -> None:
        self.lifetime = 3600.0
        self.running = True
        self.requests: list[dict[str, list[str]]] = []


@pytest.fixture
def exchange() -> Iterator[tuple[Exchange, str]]:
    state = Exchange()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            state.requests.append(form)
            if not state.running:
                self._answer(400, {"error": "invalid_grant", "error_description": "Run r ended"})
                return
            old = claims(form["subject_token"][0])
            token = jwt(old["sub"], old["serial"] + 1, state.lifetime)
            self._answer(200, {"access_token": token, "expires_in": int(state.lifetime)})

        def _answer(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield state, f"http://127.0.0.1:{server.server_port}/oauth/token"
    server.shutdown()


def auth(url: str, subject: str = "catalog:c:writer", lifetime: float = 3600) -> CatalogAuth:
    return CatalogAuth(token=SecretStr(jwt(subject, 0, lifetime)), exchange_url=url)


def test_renewal_trades_the_token_and_hands_on_the_new_one(
    exchange: tuple[Exchange, str],
) -> None:
    state, url = exchange
    published: list[str] = []
    token = RunToken(auth(url), published.append)
    first = token.value

    token.renew()

    assert claims(token.value)["serial"] == 1
    assert published == [token.value]
    assert state.requests == [
        {
            "grant_type": ["urn:ietf:params:oauth:grant-type:token-exchange"],
            "subject_token": [first],
            "subject_token_type": ["urn:ietf:params:oauth:token-type:access_token"],
        }
    ]


def test_a_refusal_says_why(exchange: tuple[Exchange, str]) -> None:
    state, url = exchange
    state.running = False

    with pytest.raises(RenewalRefused, match="Run r ended"):
        RunToken(auth(url)).renew()


def test_every_catalog_token_is_renewed_in_the_background_while_the_run_lasts(
    exchange: tuple[Exchange, str],
) -> None:
    state, url = exchange
    state.lifetime = 1.2
    published: list[tuple[str, str]] = []

    def publish(name: str, token: str) -> None:
        published.append((name, token))
        if name == "prod":
            raise RuntimeError("the Spark session is busy")

    auths = {
        "lab": auth(url, "catalog:a:writer", lifetime=1.2),
        "prod": auth(url, "catalog:b:reader", lifetime=1.2),
    }
    with renewing(auths, publish) as tokens:
        # Renewed when a quarter of its lifetime is left: about every 0.9 s.
        time.sleep(2.5)
        for name, token in tokens.items():
            assert claims(token.value)["serial"] >= 2
            first = auths[name].token.get_secret_value()
            assert claims(token.value)["sub"] == claims(first)["sub"]
            # Each new token went to Spark; a failure to hand one on stops nothing.
            assert (name, token.value) in published

        state.running = False
        time.sleep(1.2)
        refused = len(state.requests)
        time.sleep(1.2)
        # Once refused, the runner stops asking.
        assert len(state.requests) == refused
