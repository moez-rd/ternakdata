import time
from dataclasses import replace

import anyio
import httpx
import pytest
from joserfc import jwt
from joserfc.jwk import OctKey

from control_plane.auth.oidc import IdpError, InvalidTokenError, OidcClient
from tests.fake_idp import ALICE, CONFIG, FakeIdp, new_key

pytestmark = pytest.mark.anyio


@pytest.fixture
def idp() -> FakeIdp:
    return FakeIdp()


# The login's nonce, which its ID token must carry.
NONCE = "nonce-of-this-login"


@pytest.fixture
def oidc(idp: FakeIdp) -> OidcClient:
    return OidcClient(CONFIG, httpx.AsyncClient(transport=idp.transport))


async def verify(oidc: OidcClient, token: str) -> dict:
    return await oidc.verify_id_token(token, nonce=NONCE)


# Claims that pass, for tokens signed with a key that is not the IdP's.
STRANGER_CLAIMS = {
    "iss": CONFIG.issuer,
    "aud": CONFIG.client_id,
    "sub": "x",
    "exp": 2**31,
    "nonce": NONCE,
}


def id_token(idp: FakeIdp, **claims: object) -> str:
    return idp.token(**{"nonce": NONCE, **claims})


async def test_id_token(idp: FakeIdp, oidc: OidcClient) -> None:
    claims = await verify(oidc, id_token(idp))

    assert claims["sub"] == ALICE["sub"]


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param({"aud": "ternakdata-api"}, id="other audience"),
        pytest.param({"azp": "someone-else"}, id="issued to another client"),
        pytest.param({"nonce": "another-login"}, id="another login"),
        pytest.param({"iss": "https://evil.test"}, id="other issuer"),
        pytest.param({"exp": int(time.time()) - 3600}, id="expired"),
        pytest.param({"exp": None}, id="no expiry"),
        pytest.param({"sub": None}, id="no subject"),
    ],
)
async def test_rejected_id_token(idp: FakeIdp, oidc: OidcClient, claims: dict) -> None:
    with pytest.raises(InvalidTokenError):
        await verify(oidc, id_token(idp, **claims))


async def test_token_signed_by_another_key_is_rejected(oidc: OidcClient) -> None:
    stranger = new_key("key-1")  # same kid as the IdP's key, but not its key
    claims = STRANGER_CLAIMS
    token = jwt.encode({"alg": "RS256", "kid": "key-1"}, claims, stranger)

    with pytest.raises(InvalidTokenError):
        await verify(oidc, token)


async def test_symmetric_token_is_rejected(oidc: OidcClient) -> None:
    # HS256 signed with a public value must never pass as signed by the IdP.
    claims = STRANGER_CLAIMS
    token = jwt.encode({"alg": "HS256", "kid": "key-1"}, claims, OctKey.import_key(b"k" * 32))

    with pytest.raises(InvalidTokenError):
        await verify(oidc, token)


async def test_rotated_keys_are_fetched_again(idp: FakeIdp, oidc: OidcClient) -> None:
    await verify(oidc, id_token(idp))
    idp.rotate_key()

    await verify(oidc, id_token(idp))

    assert idp.jwks_fetches == 2


async def test_unknown_keys_are_not_fetched_on_every_request(
    idp: FakeIdp, oidc: OidcClient
) -> None:
    await verify(oidc, id_token(idp))
    idp.rotate_key()
    await verify(oidc, id_token(idp))
    stranger = new_key("unknown")
    claims = STRANGER_CLAIMS

    for _ in range(3):
        with pytest.raises(InvalidTokenError):
            await verify(oidc, jwt.encode({"alg": "RS256", "kid": "unknown"}, claims, stranger))

    assert idp.jwks_fetches == 2


async def test_discovery_must_name_the_configured_issuer(idp: FakeIdp) -> None:
    oidc = OidcClient(
        replace(CONFIG, issuer=CONFIG.issuer + "/"), httpx.AsyncClient(transport=idp.transport)
    )

    with pytest.raises(IdpError, match="check OIDC_ISSUER"):
        await oidc.metadata()


async def test_unreachable_idp(idp: FakeIdp, oidc: OidcClient) -> None:
    idp.down = True

    with pytest.raises(IdpError, match="unreachable"):
        await verify(oidc, id_token(idp))


async def test_concurrent_metadata_calls_fetch_discovery_once(
    idp: FakeIdp, oidc: OidcClient
) -> None:
    async with anyio.create_task_group() as tg:
        for _ in range(8):
            tg.start_soon(oidc.metadata)

    assert idp.discovery_fetches == 1


async def test_internal_url_routes_backchannel_calls_only(idp: FakeIdp) -> None:
    internal = "http://keycloak:8080/realms/ternakdata"
    seen_hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_hosts.append(f"{request.url.scheme}://{request.url.netloc.decode()}")
        return idp._handle(request)

    oidc = OidcClient(
        replace(CONFIG, internal_url=internal),
        httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )

    metadata = await oidc.metadata()
    assert metadata.authorization_endpoint.startswith(CONFIG.issuer)
    assert metadata.end_session_endpoint is not None
    assert metadata.end_session_endpoint.startswith(CONFIG.issuer)
    assert metadata.token_endpoint.startswith(internal)
    assert metadata.jwks_uri.startswith(internal)

    claims = await verify(oidc, id_token(idp))
    assert claims["sub"] == ALICE["sub"]
    assert seen_hosts == ["http://keycloak:8080", "http://keycloak:8080"]
