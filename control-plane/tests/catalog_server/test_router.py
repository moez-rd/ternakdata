"""Tokens for platform admins to debug the catalog server."""

import dataclasses
import logging
import uuid

import httpx
import pytest
from fastapi import FastAPI

from control_plane.auth.deps import get_principal
from control_plane.auth.principal import Principal
from control_plane.issuer.service import Issuer
from tests.conftest import FakeCatalogServer

pytestmark = pytest.mark.anyio

TOKENS = "/api/v1/catalog-server/tokens"
ADA = Principal(
    user_id=uuid.UUID("01a269b3-0000-7000-8000-00000000ada0"),
    username="ada",
    display_name="Ada",
    email="ada@example.com",
    groups=(),
    is_platform_admin=True,
)


def sign_in(app: FastAPI, principal: Principal) -> None:
    app.dependency_overrides[get_principal] = lambda: principal


async def test_platform_admin_gets_a_15_minute_token_for_their_own_subject(
    app: FastAPI,
    client: httpx.AsyncClient,
    issuer: Issuer,
    catalog_server: FakeCatalogServer,
    caplog: pytest.LogCaptureFixture,
) -> None:
    sign_in(app, ADA)

    with caplog.at_level(logging.WARNING):
        response = await client.post(TOKENS)

    assert response.status_code == 201, response.text
    body = response.json()
    subject = f"user:{ADA.user_id}"
    assert body["subject"] == subject
    assert 14 * 60 < body["expires_in"] <= 15 * 60
    claims = issuer.verify(body["access_token"], "lakekeeper")
    assert claims["sub"] == subject
    assert subject in catalog_server.operator_subjects
    assert f"Catalog server token issued to ada (subject {subject})" in caplog.text
    assert body["access_token"] not in caplog.text


async def test_others_get_no_token(app: FastAPI, client: httpx.AsyncClient) -> None:
    sign_in(app, dataclasses.replace(ADA, is_platform_admin=False))

    response = await client.post(TOKENS)

    assert response.status_code == 403


async def test_no_token_without_login(client: httpx.AsyncClient) -> None:
    # Authentication off: the local user has no subject of its own.
    response = await client.post(TOKENS)

    assert response.status_code == 409
    assert "configure an IdP" in response.json()["detail"]
