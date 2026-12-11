"""Long-lived resources and output port adapters owned by an application's lifespan."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import httpx

from control_plane.auth.authenticator import Authenticator
from control_plane.db import OpenDb
from control_plane.ports import (
    CatalogServer,
    ObjectStorage,
    QueryEngine,
)
from control_plane.runs.environment import RunEnvironment
from control_plane.sealing import SecretBox
from ternakdata_connectors.base import Probe


@dataclass(frozen=True)
class Runtime:
    """Shared adapters and session factory used by both HTTP dependencies and MCP tools.

    Built once in `main.lifespan` for production, or populated with in-memory fakes on
    `app.state.runtime` in tests.
    """

    open_db: OpenDb
    authenticator: Authenticator
    secret_box: SecretBox
    catalog_server: CatalogServer
    object_storage: ObjectStorage
    query_engine: QueryEngine
    # One per connector, by kind.
    probes: Mapping[str, Probe[Any]]
    run_environment: RunEnvironment
    lakekeeper_http: httpx.AsyncClient | None = None

    @property
    def issuer(self) -> str | None:
        oidc = self.authenticator.oidc
        return oidc.config.issuer if oidc is not None else None
