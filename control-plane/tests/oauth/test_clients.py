import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.oauth.clients import Client, ClientError, ClientResolver
from tests.conftest import FakeClientDocuments

pytestmark = pytest.mark.anyio

CLIENT_ID = "https://agent.example/client.json"


def client(*uris: str) -> Client:
    return Client("x", "x", uris, registered=True)


@pytest.mark.parametrize(
    ("registered", "asked", "allowed"),
    [
        ("https://agent.example/cb", "https://agent.example/cb", True),
        ("https://agent.example/cb", "https://agent.example/cb/", False),
        ("https://agent.example/cb", "https://agent.example/cb?x=1", False),
        ("https://agent.example:443/cb", "https://agent.example:8443/cb", False),
        # A native app on loopback picks a free port: any port counts (RFC 8252).
        ("http://127.0.0.1/cb", "http://127.0.0.1:51004/cb", True),
        ("http://127.0.0.1:3000/cb", "http://127.0.0.1:51004/cb", True),
        ("http://localhost/cb", "http://localhost:51004/cb", True),
        ("http://[::1]/cb", "http://[::1]:51004/cb", True),
        ("http://127.0.0.1/cb", "http://127.0.0.1:51004/other", False),
        ("http://127.0.0.1/cb", "http://localhost:51004/cb", False),
        (
            "cursor://anysphere.cursor-mcp/oauth/callback",
            "cursor://anysphere.cursor-mcp/oauth/callback",
            True,
        ),
    ],
)
def test_redirect_uri_matching(registered: str, asked: str, allowed: bool) -> None:
    assert client(registered).allows(asked) is allowed


async def test_documents_are_fetched_from_public_addresses_only(session: AsyncSession) -> None:
    async with ClientResolver(
        httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    ) as resolver:
        with pytest.raises(ClientError, match="private address"):
            await resolver.resolve(session, "https://127.0.0.1/client.json")


async def test_documents_are_cached(session: AsyncSession) -> None:
    documents = FakeClientDocuments()
    documents.publish(CLIENT_ID, client_name="Agent", redirect_uris=["http://127.0.0.1/cb"])
    http = httpx.AsyncClient(transport=documents.transport)
    async with ClientResolver(http, allow_private=True) as resolver:
        for _ in range(3):
            found = await resolver.resolve(session, CLIENT_ID)

    assert (found.name, found.redirect_uris, found.registered) == (
        "Agent",
        ("http://127.0.0.1/cb",),
        False,
    )
    assert documents.fetches == 1


async def test_large_documents_are_refused(session: AsyncSession) -> None:
    documents = FakeClientDocuments()
    documents.publish(CLIENT_ID, redirect_uris=["http://127.0.0.1/cb"], padding="x" * 10_000)
    async with ClientResolver(
        httpx.AsyncClient(transport=documents.transport), allow_private=True
    ) as resolver:
        with pytest.raises(ClientError, match="too large"):
            await resolver.resolve(session, CLIENT_ID)


async def test_name_defaults_to_the_host(session: AsyncSession) -> None:
    documents = FakeClientDocuments()
    documents.publish(CLIENT_ID, redirect_uris=["http://127.0.0.1/cb"])
    async with ClientResolver(
        httpx.AsyncClient(transport=documents.transport), allow_private=True
    ) as resolver:
        found = await resolver.resolve(session, CLIENT_ID)

    assert found.name == "agent.example"
