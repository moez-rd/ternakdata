import dataclasses

import httpx
import pytest
from fastapi import FastAPI

from control_plane.auth.deps import get_principal
from control_plane.auth.principal import LOCAL_PRINCIPAL

pytestmark = pytest.mark.anyio

VERSION = "/api/v1/version"


async def test_a_platform_admin_sees_the_version(client: httpx.AsyncClient) -> None:
    response = await client.get(VERSION)

    assert response.status_code == 200
    assert response.json() == {"version": "sha-0123abc"}


async def test_others_do_not(app: FastAPI, client: httpx.AsyncClient) -> None:
    someone = dataclasses.replace(LOCAL_PRINCIPAL, is_platform_admin=False)
    app.dependency_overrides[get_principal] = lambda: someone

    response = await client.get(VERSION)

    assert response.status_code == 403
