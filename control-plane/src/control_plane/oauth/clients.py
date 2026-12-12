"""Who an MCP client is: a Client ID Metadata Document, or a client a platform admin
registered. There is no dynamic client registration.

A Client ID Metadata Document is JSON the client publishes at an HTTPS URL, which is its
client_id (draft-ietf-oauth-client-id-metadata-document). Only public clients are
supported: PKCE is their proof, and their redirect URIs are where codes may go.
"""

import json
import time
import uuid
from dataclasses import dataclass
from typing import Self
from urllib.parse import SplitResult, urlsplit

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.oauth.models import CLIENT_ID_LENGTH, McpClient
from ternakdata_connectors.base import SourceError
from ternakdata_connectors.rest_api.probe import check_public

# Bounds on fetching a metadata document: the URL comes from whoever starts a sign-in.
FETCH_TIMEOUT = 5
MAX_DOCUMENT_BYTES = 5 * 1024
# How long a fetched document is trusted, in seconds, and how many are kept.
CACHE_SECONDS = 600
CACHE_SIZE = 500
# Loopback redirect URIs may use any port: native apps pick a free one (RFC 8252, 7.3).
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
# Schemes a redirect URI may never use: the browser would run or read what follows.
FORBIDDEN_SCHEMES = {"javascript", "data", "file", "vbscript", "about", "blob"}
MAX_NAME_LENGTH = 100


class ClientError(Exception):
    """The client cannot sign anyone in. The message is shown to the person signing in."""


@dataclass(frozen=True)
class Client:
    client_id: str
    name: str
    redirect_uris: tuple[str, ...]
    # True: a platform admin registered it. False: it published a metadata document.
    registered: bool

    def allows(self, redirect_uri: str) -> bool:
        """Whether codes may go to `redirect_uri`: one of the client's, exactly, except for
        the port of a loopback URI."""
        if redirect_uri in self.redirect_uris:
            return True
        asked = urlsplit(redirect_uri)
        if asked.scheme != "http" or asked.hostname not in LOOPBACK_HOSTS:
            return False
        return any(
            _without_port(urlsplit(uri)) == _without_port(asked) for uri in self.redirect_uris
        )


def _without_port(url: SplitResult) -> tuple[str, str | None, str, str]:
    return (url.scheme, url.hostname, url.path, url.query)


def check_redirect_uri(uri: str) -> None:
    """Raises ValueError unless `uri` may receive codes: absolute, without a fragment,
    HTTPS or loopback HTTP, or a native app's own scheme."""
    parts = urlsplit(uri)
    scheme = parts.scheme.lower()
    if not scheme or parts.fragment or "#" in uri:
        raise ValueError(f"Not an absolute URI without a fragment: {uri}")
    if scheme in FORBIDDEN_SCHEMES:
        raise ValueError(f"The scheme {scheme} is not allowed: {uri}")
    if scheme == "http" and parts.hostname not in LOOPBACK_HOSTS:
        raise ValueError(f"Plain HTTP only on loopback (127.0.0.1, [::1], localhost): {uri}")
    if scheme in ("http", "https") and not parts.hostname:
        raise ValueError(f"No host: {uri}")


class ClientResolver:
    """Finds clients: registered ones in the database, the others by fetching their
    metadata document, kept for CACHE_SECONDS."""

    def __init__(self, http: httpx.AsyncClient | None = None, allow_private: bool = False) -> None:
        # Documents are fetched only from public addresses, so a sign-in link cannot make
        # the control plane call inward. `allow_private` is for tests.
        self._allow_private = allow_private
        self._http = http or httpx.AsyncClient(timeout=FETCH_TIMEOUT)
        self._cache: dict[str, tuple[float, Client]] = {}

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._http.aclose()

    async def resolve(self, db: AsyncSession, client_id: str) -> Client:
        try:
            registered_id = uuid.UUID(client_id)
        except ValueError:
            return await self._document(client_id)
        found = await db.get(McpClient, registered_id)
        if found is None:
            raise ClientError("This app is not registered here")
        return Client(str(found.id), found.name, tuple(found.redirect_uris), registered=True)

    async def _document(self, client_id: str) -> Client:
        cached = self._cache.get(client_id)
        if cached is not None and cached[0] > time.monotonic():
            return cached[1]
        client = await self._fetch(client_id)
        if len(self._cache) >= CACHE_SIZE:
            self._cache.pop(next(iter(self._cache)))
        self._cache[client_id] = (time.monotonic() + CACHE_SECONDS, client)
        return client

    async def _fetch(self, client_id: str) -> Client:
        url = _document_url(client_id)
        if not self._allow_private:
            try:
                await check_public(url.hostname or "")
            except SourceError as exc:
                raise ClientError(
                    f"This app's metadata document cannot be fetched: {exc}"
                ) from None
        try:
            async with self._http.stream(
                "GET", client_id, headers={"Accept": "application/json"}, follow_redirects=False
            ) as response:
                if response.status_code != httpx.codes.OK:
                    raise ClientError(
                        f"This app's metadata document answered {response.status_code}"
                    )
                body = b""
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_DOCUMENT_BYTES:
                        raise ClientError("This app's metadata document is too large")
        except httpx.HTTPError as exc:
            raise ClientError(
                f"This app's metadata document cannot be fetched ({type(exc).__name__})"
            ) from None
        return _client_from(client_id, body)


def _document_url(client_id: str) -> SplitResult:
    """The parsed client_id, if it is a URL a metadata document may live at."""
    if len(client_id) > CLIENT_ID_LENGTH:
        raise ClientError("This app's client_id is too long")
    url = urlsplit(client_id)
    segments = url.path.split("/")
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.fragment
        or url.path in ("", "/")
        or "." in segments
        or ".." in segments
    ):
        raise ClientError(
            "This app's client_id is neither a registered client nor an HTTPS URL of a "
            "Client ID Metadata Document"
        )
    return url


def _client_from(client_id: str, body: bytes) -> Client:
    try:
        document = json.loads(body)
    except ValueError:
        raise ClientError("This app's metadata document is not JSON") from None
    if not isinstance(document, dict):
        raise ClientError("This app's metadata document is not a JSON object")
    if document.get("client_id") != client_id:
        raise ClientError("This app's metadata document names another client_id")
    if document.get("token_endpoint_auth_method", "none") != "none":
        raise ClientError("Only public clients are supported (token_endpoint_auth_method: none)")
    uris = document.get("redirect_uris")
    if not isinstance(uris, list) or not uris or not all(isinstance(u, str) for u in uris):
        raise ClientError("This app's metadata document has no redirect_uris")
    for uri in uris:
        try:
            check_redirect_uri(uri)
        except ValueError as exc:
            raise ClientError(
                f"This app's metadata document has a bad redirect URI. {exc}"
            ) from None
    name = document.get("client_name")
    host = urlsplit(client_id).hostname or client_id
    if not isinstance(name, str) or not name.strip():
        name = host
    return Client(client_id, name.strip()[:MAX_NAME_LENGTH], tuple(uris), registered=False)
