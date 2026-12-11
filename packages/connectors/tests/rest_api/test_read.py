from typing import Any

import pytest
from pydantic import ValidationError

from ternakdata_connectors.base import Options
from ternakdata_connectors.rest_api.models import RestApiSettings, RestApiSource, RestResource
from ternakdata_connectors.rest_api.read import (
    PrivateAddressError,
    check_public,
    guarded_session,
    read,
    resource_config,
)

TOKEN = "api-token-123"
RESOURCES: list[dict[str, Any]] = [
    {
        "name": "orders",
        "path": "orders",
        "mode": "merge",
        "primary_key": ["id"],
        "cursor": {
            "field": "updated_at",
            "param": "updated_since",
            "initial_value": "2026-01-01T00:00:00Z",
        },
    },
    {"name": "order_items", "path": "orders/{orders.id}/items", "mode": "append"},
]


def source(resources: list[dict[str, Any]] = RESOURCES) -> RestApiSource:
    return RestApiSource.model_validate({"resources": resources})


def test_a_source_names_its_tables() -> None:
    orders, items = source().resources

    assert source().table_names == ["orders", "order_items"]
    assert items.parent == ("orders", "id")
    assert orders.max_nesting == 1


@pytest.mark.parametrize(
    ("resources", "message"),
    [
        ([{"name": "a", "path": "a", "mode": "merge"}], "merge needs a primary_key"),
        (
            [
                {
                    "name": "a",
                    "path": "a",
                    "mode": "replace",
                    "cursor": {"field": "u", "param": "since", "initial_value": "0"},
                }
            ],
            "takes no cursor",
        ),
        ([{"name": "a", "path": "a/{b.id}/{c.id}", "mode": "append"}], "one {resource.field}"),
        ([{"name": "a", "path": "a/{id}", "mode": "append"}], "one {resource.field}"),
        ([{"name": "a", "path": "a/{b.id}", "mode": "append"}], "not another resource"),
        ([{"name": "a", "path": "a/{a.id}", "mode": "append"}], "not another resource"),
        (
            [
                {"name": "a", "path": "a", "mode": "append"},
                {"name": "b", "path": "a/{a.id}", "mode": "append"},
                {"name": "c", "path": "b/{b.id}", "mode": "append"},
            ],
            "one level only",
        ),
        (
            [
                {"name": "a", "path": "a", "mode": "append"},
                {
                    "name": "b",
                    "path": "a/{a.id}",
                    "mode": "append",
                    "cursor": {"field": "u", "param": "since", "initial_value": "0"},
                },
            ],
            "child resource",
        ),
        (
            [
                {"name": "a", "path": "a", "mode": "append"},
                {"name": "a", "path": "b", "mode": "append"},
            ],
            "once",
        ),
        ([{"name": "a", "path": "a", "mode": "append", "max_nesting": 4}], "max_nesting"),
        ([{"name": "a", "path": "https://evil.example.com/a", "mode": "append"}], "no scheme"),
    ],
)
def test_invalid_resources(resources: list[dict[str, Any]], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        source(resources)


def test_a_resource_as_dlt_takes_it() -> None:
    orders, items = source().resources

    assert resource_config(orders) == {
        "name": "orders",
        "endpoint": {
            "path": "orders",
            "params": {
                "updated_since": {
                    "type": "incremental",
                    "cursor_path": "updated_at",
                    "initial_value": "2026-01-01T00:00:00Z",
                }
            },
            "paginator": "auto",
        },
        "write_disposition": {"disposition": "merge", "strategy": "upsert"},
        "max_table_nesting": 1,
        "primary_key": ["id"],
    }
    assert resource_config(items)["endpoint"]["path"] == "orders/{resources.orders.id}/items"
    assert resource_config(items)["include_from_parent"] == ["id"]


def test_paginators_and_selectors_reach_dlt() -> None:
    resource = RestResource.model_validate(
        {
            "name": "users",
            "path": "users",
            "params": {"status": "active"},
            "data_selector": "data.items",
            "mode": "replace",
            "paginator": {
                "type": "offset",
                "limit": 50,
                "offset_param": "skip",
                "limit_param": "take",
                "total_path": None,
            },
        }
    )

    endpoint = resource_config(resource)["endpoint"]

    assert endpoint["params"] == {"status": "active"}
    assert endpoint["data_selector"] == "data.items"
    assert endpoint["paginator"] == {
        "type": "offset",
        "limit": 50,
        "offset_param": "skip",
        "limit_param": "take",
        "total_path": None,
    }


@pytest.mark.parametrize(
    "auth",
    [
        {"type": "bearer"},
        {"type": "api_key", "name": "X-API-Key", "location": "header"},
        {"type": "basic", "username": "me"},
        {
            "type": "oauth2_client_credentials",
            "token_url": "https://id.example.com/token",
            "client_id": "c",
        },
    ],
)
def test_dlt_builds_the_source(auth: dict[str, Any]) -> None:
    settings = RestApiSettings.model_validate(
        {"base_url": "https://api.example.com/v1", "auth": auth}
    )

    # Builds the dlt source without calling the API: the config is one dlt accepts.
    dlt_source = read(settings, TOKEN, source(), Options())

    assert set(dlt_source.resources) == {"orders", "order_items"}


@pytest.mark.parametrize("host", ["127.0.0.1", "10.1.2.3", "169.254.169.254", "::1", "localhost"])
def test_private_addresses_are_refused(host: str) -> None:
    with pytest.raises(PrivateAddressError, match="private address"):
        check_public(host)


def test_public_addresses_pass() -> None:
    check_public("8.8.8.8")


def test_the_session_checks_every_request() -> None:
    # Nothing is sent: the check refuses before the request leaves.
    with pytest.raises(PrivateAddressError):
        guarded_session(allow_private=False).get("http://127.0.0.1:9/next-page")
