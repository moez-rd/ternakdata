"""RestApiProbe against a fake API (httpx.MockTransport)."""

import base64
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from ternakdata_connectors.base import RequestError, SourceError
from ternakdata_connectors.rest_api.models import RestApiSettings, RestResource
from ternakdata_connectors.rest_api.probe import RestApiProbe, check_public

pytestmark = pytest.mark.anyio

BASE = "https://api.example.com/v1"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def login(
    auth: dict[str, Any] | None = None, secret: str | None = None, **kw: Any
) -> tuple[RestApiSettings, str | None]:
    """A connection's settings, and its secret."""
    settings = RestApiSettings.model_validate(
        {
            "base_url": kw.get("base_url", BASE),
            "auth": auth or {"type": "none"},
            "headers": {"Accept": "application/json"},
            "check_path": kw.get("check_path"),
        }
    )
    return settings, secret


def resource(**fields: Any) -> RestResource:
    return RestResource.model_validate(
        {"name": "orders", "path": "orders", "mode": "replace"} | fields
    )


class Api:
    """A fake API: answers with `handler`, and keeps every request."""

    def __init__(self, handler: Callable[[httpx.Request], httpx.Response]) -> None:
        self.requests: list[httpx.Request] = []
        self.handler = handler

    def probe(self, allow_private: bool = True) -> RestApiProbe:
        def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return self.handler(request)

        return RestApiProbe(allow_private, httpx.MockTransport(handle))


def answer(body: Any, status: int = 200) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _: httpx.Response(status, json=body)


async def test_check_calls_the_check_path() -> None:
    api = Api(answer({"id": "me"}))

    await api.probe().check(*login(check_path="me"))

    (request,) = api.requests
    assert str(request.url) == f"{BASE}/me"
    assert request.headers["accept"] == "application/json"


async def test_a_query_in_the_check_path_is_kept() -> None:
    api = Api(answer({}))
    auth = {"type": "api_key", "name": "key", "location": "query"}

    await api.probe().check(*login(auth, "s3cret", check_path="forecast?adm4=31.71"))

    assert dict(api.requests[0].url.params) == {"adm4": "31.71", "key": "s3cret"}


async def test_check_fails_on_an_error_status() -> None:
    api = Api(answer({"error": "bad token"}, 401))

    with pytest.raises(SourceError, match=r"answered 401: \{\"error\": ?\"bad token\"\}"):
        await api.probe().check(*login(check_path="me"))


async def test_without_a_check_path_any_answer_will_do() -> None:
    api = Api(answer({}, 404))

    await api.probe().check(*login())

    assert str(api.requests[0].url) == BASE


@pytest.mark.parametrize(
    ("auth", "where", "expected"),
    [
        ({"type": "bearer"}, "header", ("authorization", "Bearer s3cret")),
        (
            {"type": "api_key", "name": "X-Key", "location": "header"},
            "header",
            ("x-key", "s3cret"),
        ),
        ({"type": "api_key", "name": "key", "location": "query"}, "query", ("key", "s3cret")),
        (
            {"type": "basic", "username": "me"},
            "header",
            ("authorization", "Basic " + base64.b64encode(b"me:s3cret").decode()),
        ),
    ],
)
async def test_auth(auth: dict[str, Any], where: str, expected: tuple[str, str]) -> None:
    api = Api(answer([]))

    await api.probe().check(*login(auth, "s3cret", check_path="me"))

    request = api.requests[0]
    found = request.headers if where == "header" else request.url.params
    assert found[expected[0]] == expected[1]


async def test_oauth2_gets_a_token_first() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 60})
        return httpx.Response(200, json=[])

    api = Api(handler)
    auth = {
        "type": "oauth2_client_credentials",
        "token_url": "https://id.example.com/token",
        "client_id": "ternak",
        "scope": "read",
    }

    await api.probe().check(*login(auth, "client-secret", check_path="me"))

    token, call = api.requests
    form = dict(httpx.QueryParams(token.content.decode()))
    assert form == {
        "client_id": "ternak",
        "client_secret": "client-secret",
        "grant_type": "client_credentials",
        "scope": "read",
    }
    assert call.headers["authorization"] == "Bearer tok"


async def test_a_refused_token_says_why() -> None:
    api = Api(answer({"error": "invalid_client"}, 401))
    auth = {
        "type": "oauth2_client_credentials",
        "token_url": "https://id.example.com/t",
        "client_id": "c",
    }

    with pytest.raises(SourceError, match="token URL answered 401"):
        await api.probe().check(*login(auth, "wrong"))


async def test_sample_finds_the_rows() -> None:
    api = Api(answer({"meta": {"count": 2}, "data": [{"id": 1}, {"id": 2}], "next": None}))

    sample = await api.probe().sample(*login(), resource(), None)

    assert (sample.url, sample.data_selector, sample.row_count) == (f"{BASE}/orders", "data", 2)
    assert list(sample.rows) == [{"id": 1}, {"id": 2}]


@pytest.mark.parametrize(
    ("body", "selector", "rows"),
    [
        ([{"id": 1}], None, [{"id": 1}]),
        ({"result": {"items": [{"id": 1}]}}, "result.items", [{"id": 1}]),
        ({"id": 1}, None, [{"id": 1}]),
        ([1, 2], None, [{"value": 1}, {"value": 2}]),
    ],
)
async def test_sample_shapes(body: Any, selector: str | None, rows: list[Any]) -> None:
    api = Api(answer(body))

    sample = await api.probe().sample(*login(), resource(data_selector=selector), None)

    assert list(sample.rows) == rows


async def test_a_selector_that_finds_nothing_says_so() -> None:
    api = Api(answer({"data": []}))

    with pytest.raises(SourceError, match="nothing at items"):
        await api.probe().sample(*login(), resource(data_selector="items"), None)


async def test_sample_sends_the_first_page_and_first_run_params() -> None:
    api = Api(answer([]))
    orders = resource(
        params={"status": "paid"},
        mode="append",
        paginator={"type": "offset", "limit": 50, "offset_param": "skip", "limit_param": "take"},
        cursor={"field": "updated_at", "param": "since", "initial_value": "2026-01-01"},
    )

    await api.probe().sample(*login(), orders, None)

    assert dict(api.requests[0].url.params) == {
        "status": "paid",
        "take": "50",
        "skip": "0",
        "since": "2026-01-01",
    }


async def test_a_child_is_tried_with_the_first_row_of_its_parent() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/orders"):
            return httpx.Response(200, json=[{"id": 7}, {"id": 8}])
        return httpx.Response(200, json=[{"sku": "A"}])

    api = Api(handler)
    items = resource(name="items", path="orders/{orders.id}/items", mode="append")

    sample = await api.probe().sample(*login(), items, resource())

    assert sample.url == f"{BASE}/orders/7/items"
    assert list(sample.rows) == [{"sku": "A", "_orders_id": 7}]


async def test_an_api_key_in_the_query_is_hidden() -> None:
    api = Api(answer([]))
    auth = {"type": "api_key", "name": "key", "location": "query"}

    sample = await api.probe().sample(*login(auth, "s3cret"), resource(), None)

    assert "s3cret" not in sample.url


async def test_an_answer_that_is_not_json_says_so() -> None:
    api = Api(lambda _: httpx.Response(200, text="<html>", headers={"content-type": "text/html"}))

    with pytest.raises(SourceError, match=r"did not answer JSON \(text/html\)"):
        await api.probe().sample(*login(), resource(), None)


@pytest.mark.parametrize("host", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "::1", "localhost"])
async def test_private_addresses_are_refused(host: str) -> None:
    with pytest.raises(SourceError, match="private address"):
        await check_public(host)


async def test_public_addresses_pass() -> None:
    await check_public("8.8.8.8")


async def test_the_guard_refuses_before_sending() -> None:
    api = Api(answer([]))

    with pytest.raises(SourceError, match="private address"):
        await api.probe(allow_private=False).check(*login(base_url="http://127.0.0.1:8080"))
    assert api.requests == []


async def test_the_guard_checks_redirects() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest"})

    api = Api(handler)

    with pytest.raises(SourceError, match="private address"):
        await api.probe(allow_private=False).check(
            *login(base_url="https://8.8.8.8", check_path="me")
        )
    assert len(api.requests) == 1


async def test_a_child_needs_its_parent() -> None:
    api = Api(answer([]))
    items = resource(name="items", path="orders/{orders.id}/items", mode="append")

    with pytest.raises(RequestError, match="send it as the parent"):
        await api.probe().sample(*login(), items, None)
    with pytest.raises(RequestError, match="reads from orders"):
        await api.probe().sample(*login(), items, resource(name="customers"))
    assert api.requests == []
