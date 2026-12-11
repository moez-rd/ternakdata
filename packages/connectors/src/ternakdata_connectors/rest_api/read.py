"""Reads REST API resources with dlt's rest_api."""

import ipaddress
import socket
from typing import Any
from urllib.parse import urlsplit

from dlt.sources import DltSource
from dlt.sources.helpers.requests import Client
from dlt.sources.rest_api import rest_api_source
from requests import PreparedRequest, Response, Session

from ternakdata_connectors.base import Options
from ternakdata_connectors.rest_api.models import (
    PLACEHOLDER,
    RestApiSettings,
    RestApiSource,
    RestResource,
)
from ternakdata_connectors.types import write_disposition


class PrivateAddressError(Exception):
    """A request was about to go to a private address, which the options forbid."""


def read(
    settings: RestApiSettings, secret: str | None, source: RestApiSource, options: Options
) -> DltSource:
    session = guarded_session(options.allow_private)
    client: dict[str, Any] = {
        "base_url": settings.base_url,
        "headers": dict(settings.headers),
        "session": session,
    }
    auth = _auth(settings, secret, session)
    if auth is not None:
        client["auth"] = auth
    return rest_api_source(
        {"client": client, "resources": [resource_config(r) for r in source.resources]},  # ty: ignore[invalid-argument-type]
        name="rest_api",
    )


def _auth(settings: RestApiSettings, secret: str | None, session: Session) -> dict[str, Any] | None:
    """The auth as dlt's rest_api takes it."""
    auth = settings.auth
    secret = secret or ""
    match auth.type:
        case "bearer":
            return {"type": "bearer", "token": secret}
        case "api_key":
            return {
                "type": "api_key",
                "name": auth.name,
                "api_key": secret,
                "location": auth.location,
            }
        case "basic":
            return {"type": "http_basic", "username": auth.username, "password": secret}
        case "oauth2_client_credentials":
            return {
                "type": "oauth2_client_credentials",
                "access_token_url": auth.token_url,
                "client_id": auth.client_id,
                "client_secret": secret,
                "access_token_request_data": {"scope": auth.scope} if auth.scope else {},
                "session": session,
            }
    return None


def resource_config(resource: RestResource) -> dict[str, Any]:
    """A resource as dlt's rest_api takes it."""
    params: dict[str, Any] = dict(resource.params)
    if resource.cursor is not None:
        params[resource.cursor.param] = {
            "type": "incremental",
            "cursor_path": resource.cursor.field,
            "initial_value": resource.cursor.initial_value,
        }
    paginator = resource.paginator
    endpoint: dict[str, Any] = {
        # {orders.id} is ours; dlt writes {resources.orders.id}.
        "path": PLACEHOLDER.sub(lambda m: "{resources." + m.group(1) + "}", resource.path),
        "params": params,
        "paginator": "auto" if paginator.type == "auto" else paginator.model_dump(),
    }
    if resource.data_selector is not None:
        endpoint["data_selector"] = resource.data_selector
    config: dict[str, Any] = {
        "name": resource.name,
        "endpoint": endpoint,
        "write_disposition": write_disposition(resource.mode),
        "max_table_nesting": resource.max_nesting,
    }
    if resource.primary_key:
        config["primary_key"] = resource.primary_key
    if resource.parent is not None:
        # Ties each row to its parent's, as the column _<parent>_<field>: dlt keeps none of
        # the parent's fields otherwise.
        config["include_from_parent"] = [resource.parent[1]]
    return config


def guarded_session(allow_private: bool) -> Session:
    """dlt's session (retries on 429 and 5xx, Retry-After), checking every request first,
    redirects and next-page links included: none may go to a private address unless allowed."""
    session = Client(raise_for_status=False).session
    if allow_private:
        return session
    send = session.send

    def checked_send(request: PreparedRequest, **kwargs: Any) -> Response:
        check_public(urlsplit(request.url or "").hostname or "")
        return send(request, **kwargs)

    session.send = checked_send
    return session


def check_public(host: str) -> None:
    """Raises PrivateAddressError unless every address of `host` is a public one."""
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        infos = socket.getaddrinfo(host, None)
        addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
    for address in addresses:
        if not address.is_global:
            raise PrivateAddressError(
                f"{host} is at a private address ({address}). Ternakdata calls only public "
                "ones, unless ALLOW_PRIVATE_SOURCES is set"
            )
