"""A dlt source for the example shop's REST API (examples/source-rest-api): its customers,
and the orders changed since the last run."""

from collections.abc import Iterator
from typing import Any

import dlt
from dlt.sources.helpers import requests


@dlt.source(name="shop")
def source(settings: dict[str, str], secret: str | None) -> Any:
    """`settings` holds the custom connection's values by name; `secret` is its secret."""
    base = settings["base_url"].rstrip("/")
    headers = {"Authorization": f"Bearer {secret}"}

    def pages(url: str | None, params: dict[str, str] | None = None) -> Iterator[list[dict]]:
        # Each page links the next one, with the same query.
        while url:
            response = requests.get(url, headers=headers, params=params)
            response.raise_for_status()
            body = response.json()
            yield body["data"]
            url, params = body["next"], None

    @dlt.resource(primary_key="id", write_disposition="merge")
    def customers() -> Iterator[list[dict]]:
        yield from pages(f"{base}/customers")

    @dlt.resource(primary_key="id", write_disposition="merge")
    def orders(
        updated_at: Any = dlt.sources.incremental(
            "updated_at", initial_value="2026-01-01T00:00:00Z"
        ),
    ) -> Iterator[list[dict]]:
        # dlt keeps the latest updated_at beside the tables: the next run asks only for
        # orders changed since then.
        yield from pages(f"{base}/orders", {"updated_since": updated_at.last_value})

    return customers, orders
