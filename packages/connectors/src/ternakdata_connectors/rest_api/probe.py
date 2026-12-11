"""Checks a REST API connection and tries its resources, with httpx.

Asks the way the reader (dlt's rest_api source) does, so what works here works in a run:
the same auth, the first page's parameters, and the same rules for finding the rows.
"""

import base64
import ipaddress
import json
from dataclasses import replace
from typing import Any

import anyio
import httpx

from ternakdata_connectors.base import Probe, RequestError, Sample, SourceError
from ternakdata_connectors.rest_api.models import (
    PLACEHOLDER,
    ApiKeyAuth,
    BasicAuth,
    BearerAuth,
    OAuth2ClientCredentials,
    RestApiSettings,
    RestResource,
)

TIMEOUT = 15
SAMPLE_ROWS = 20


class RestApiProbe(Probe[RestApiSettings]):
    def __init__(
        self, allow_private: bool = False, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.allow_private = allow_private
        self.transport = transport  # tests hand in a MockTransport

    async def check(self, settings: RestApiSettings, secret: str | None) -> None:
        async with self._client() as client:
            headers, params = await self._auth(client, settings, secret)
            if settings.check_path is None:
                # Any answer will do: the host is there and we got a token if one is needed.
                await self._get(
                    client, _url(settings.base_url, ""), headers, params, any_status=True
                )
                return
            await self._get(client, _url(settings.base_url, settings.check_path), headers, params)

    async def sample(
        self,
        settings: RestApiSettings,
        secret: str | None,
        resource: RestResource,
        parent: RestResource | None,
    ) -> Sample:
        async with self._client() as client:
            headers, params = await self._auth(client, settings, secret)
            path = resource.path
            if resource.parent is not None:
                if parent is None or parent.name != resource.parent[0]:
                    raise RequestError(
                        f"Resource {resource.name} reads from {resource.parent[0]}: "
                        "send it as the parent"
                    )
                first = await self._page(client, settings, parent, parent.path, headers, params)
                if not first.rows:
                    raise SourceError(f"{parent.name} has no rows to try {resource.name} with")
                value = _pick(first.rows[0], resource.parent[1])
                if value is None:
                    raise SourceError(f"The first row of {parent.name} has no {resource.parent[1]}")
                path = PLACEHOLDER.sub(str(value), path)
                sample = await self._page(client, settings, resource, path, headers, params)
                # As the runner writes them: tied to the parent's row.
                key = f"_{parent.name}_{resource.parent[1]}"
                return replace(sample, rows=[{**row, key: value} for row in sample.rows])
            return await self._page(client, settings, resource, path, headers, params)

    async def _page(
        self,
        client: httpx.AsyncClient,
        settings: RestApiSettings,
        resource: RestResource,
        path: str,
        headers: dict[str, str],
        params: dict[str, str],
    ) -> Sample:
        query = {**resource.params, **_first_page(resource), **params}
        response = await self._get(client, _url(settings.base_url, path), headers, query)
        try:
            body = response.json()
        except json.JSONDecodeError:
            kind = response.headers.get("content-type", "no content type")
            url = _shown(response.request.url, settings)
            raise SourceError(f"{url} did not answer JSON ({kind})") from None
        selector, rows = _rows(body, resource.data_selector)
        return Sample(
            url=_shown(response.request.url, settings),
            data_selector=selector,
            rows=rows[:SAMPLE_ROWS],
            row_count=len(rows),
        )

    async def _auth(
        self, client: httpx.AsyncClient, settings: RestApiSettings, secret: str | None
    ) -> tuple[dict[str, str], dict[str, str]]:
        """The headers and query parameters of every request: the connection's own, and its
        auth's."""
        headers = dict(settings.headers)
        params: dict[str, str] = {}
        secret = secret or ""
        match settings.auth:
            case BearerAuth():
                headers["Authorization"] = f"Bearer {secret}"
            case ApiKeyAuth(name=name, location="query"):
                params[name] = secret
            case ApiKeyAuth(name=name):
                headers[name] = secret
            case BasicAuth(username=username):
                pair = base64.b64encode(f"{username}:{secret}".encode()).decode()
                headers["Authorization"] = f"Basic {pair}"
            case OAuth2ClientCredentials() as oauth:
                headers["Authorization"] = f"Bearer {await self._token(client, oauth, secret)}"
        return headers, params

    async def _token(
        self, client: httpx.AsyncClient, auth: OAuth2ClientCredentials, secret: str
    ) -> str:
        # As dlt's OAuth2ClientCredentials asks: the client in the form body.
        data = {
            "client_id": auth.client_id,
            "client_secret": secret,
            "grant_type": "client_credentials",
        }
        if auth.scope:
            data["scope"] = auth.scope
        try:
            response = await client.post(auth.token_url, data=data)
        except httpx.HTTPError as exc:
            raise SourceError(f"Could not reach the token URL: {_reason(exc)}") from None
        if not response.is_success:
            raise SourceError(f"The token URL answered {response.status_code}: {_text(response)}")
        try:
            return str(response.json()["access_token"])
        except json.JSONDecodeError, KeyError, TypeError:
            raise SourceError("The token URL answered without an access_token") from None

    async def _get(
        self,
        client: httpx.AsyncClient,
        url: str,
        headers: dict[str, str],
        params: dict[str, str],
        *,
        any_status: bool = False,
    ) -> httpx.Response:
        # Merged into the URL's own query, as in "me?verbose=1": httpx's params= replaces it.
        target = httpx.URL(url).copy_merge_params(params)
        try:
            response = await client.get(target, headers=headers)
        except SourceError:
            raise
        except httpx.HTTPError as exc:
            raise SourceError(f"Could not reach {url}: {_reason(exc)}") from None
        if not any_status and not response.is_success:
            raise SourceError(f"GET {url} answered {response.status_code}: {_text(response)}")
        return response

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=TIMEOUT,
            follow_redirects=True,
            transport=self.transport,
            # Every request, redirects included: the API may not send us inward.
            event_hooks={"request": [self._guard]},
        )

    async def _guard(self, request: httpx.Request) -> None:
        if not self.allow_private:
            await check_public(request.url.host)


async def check_public(host: str) -> None:
    """Raises SourceError unless every address of `host` is a public one."""
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            infos = await anyio.getaddrinfo(host, None)
        except OSError as exc:
            raise SourceError(f"Could not find {host}: {exc}") from None
        addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
    for address in addresses:
        if not address.is_global:
            raise SourceError(
                f"{host} is at a private address ({address}). Ternakdata calls only public "
                "ones, unless ALLOW_PRIVATE_SOURCES is set"
            )


def _url(base_url: str, path: str) -> str:
    return base_url.rstrip("/") + "/" + path.lstrip("/") if path else base_url


def _first_page(resource: RestResource) -> dict[str, str]:
    """The query parameters of the first page and of the first run, as the runner sends them."""
    params: dict[str, str] = {}
    paginator = resource.paginator
    if paginator.type == "offset":
        params |= {paginator.limit_param: str(paginator.limit), paginator.offset_param: "0"}
    elif paginator.type == "page_number":
        params[paginator.page_param] = str(paginator.base_page)
    if resource.cursor is not None:
        params[resource.cursor.param] = resource.cursor.initial_value
    return params


def _rows(body: Any, selector: str | None) -> tuple[str | None, list[dict[str, Any]]]:
    """The rows in a body, and where they were. Without a selector, as dlt finds them: the
    body if it is a list, else the first list in it."""
    if selector is not None:
        found = _pick(body, selector)
        if found is None:
            raise SourceError(f"The answer has nothing at {selector}")
    elif isinstance(body, list):
        found = body
    elif isinstance(body, dict):
        selector = next((key for key, value in body.items() if isinstance(value, list)), None)
        found = body[selector] if selector is not None else body
    else:
        found = body
    items = found if isinstance(found, list) else [found]
    return selector, [item if isinstance(item, dict) else {"value": item} for item in items]


def _pick(value: Any, path: str) -> Any:
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _shown(url: httpx.URL, settings: RestApiSettings) -> str:
    """The URL as users may see it: an API key in the query is hidden."""
    if isinstance(settings.auth, ApiKeyAuth) and settings.auth.location == "query":
        url = url.copy_set_param(settings.auth.name, "***")
    return str(url)


def _text(response: httpx.Response) -> str:
    return " ".join(response.text.split())[:200] or "(empty)"


def _reason(exc: httpx.HTTPError) -> str:
    return str(exc) or type(exc).__name__
