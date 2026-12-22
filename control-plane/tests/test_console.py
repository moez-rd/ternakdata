from collections.abc import AsyncGenerator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from control_plane.console import IMMUTABLE, REVALIDATE, mount_console
from tests.naming import NamingTransport

pytestmark = pytest.mark.anyio

INDEX = "<!doctype html><title>console</title>"


@pytest.fixture
def build(tmp_path: Path) -> Path:
    """A minimal console build, laid out the way Vite writes dist/."""
    (tmp_path / "index.html").write_text(INDEX)
    (tmp_path / "favicon.svg").write_text("<svg/>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-abc123.js").write_text("console.log(1)")
    return tmp_path


@pytest.fixture
async def client(build: Path) -> AsyncGenerator[httpx.AsyncClient]:
    app = FastAPI()

    @app.get("/api/v1/ping")
    async def ping() -> str:
        return "pong"

    mount_console(app, build)
    transport = NamingTransport(app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_index(client: httpx.AsyncClient) -> None:
    response = await client.get("/console/")

    assert response.status_code == 200
    assert response.text == INDEX
    assert response.headers["cache-control"] == REVALIDATE
    # The consent page lets an agent in: no other site may frame it to trick a click.
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["content-security-policy"] == "frame-ancestors 'none'"


@pytest.mark.parametrize(
    "path",
    [
        "/console/projects",
        "/console/p/sales/catalogs/prod",
        # A workspace file's page.
        "/console/p/sales/workspace/shared/load/main.py",
    ],
)
async def test_router_paths_get_index(client: httpx.AsyncClient, path: str) -> None:
    response = await client.get(path)

    assert response.status_code == 200
    assert response.text == INDEX
    assert response.headers["cache-control"] == REVALIDATE


async def test_hashed_asset_is_cached_for_good(client: httpx.AsyncClient) -> None:
    response = await client.get("/console/assets/index-abc123.js")

    assert response.status_code == 200
    assert response.headers["cache-control"] == IMMUTABLE


async def test_other_file_is_revalidated(client: httpx.AsyncClient) -> None:
    response = await client.get("/console/favicon.svg")

    assert response.status_code == 200
    assert response.headers["cache-control"] == REVALIDATE


@pytest.mark.parametrize("path", ["/console/assets/missing.js", "/console/missing.png"])
async def test_missing_file_is_404(client: httpx.AsyncClient, path: str) -> None:
    assert (await client.get(path)).status_code == 404


@pytest.mark.parametrize("path", ["/", "/console"])
async def test_redirects_to_console(client: httpx.AsyncClient, path: str) -> None:
    response = await client.get(path)

    assert response.is_redirect
    assert response.headers["location"].endswith("/console/")


async def test_api_is_untouched(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/ping")).json() == "pong"
    assert (await client.get("/api/v1/missing")).headers["content-type"] == "application/json"


def test_missing_build_fails_at_startup(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="console:build"):
        mount_console(FastAPI(), tmp_path)
