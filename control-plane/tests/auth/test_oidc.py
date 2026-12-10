import time
from dataclasses import replace

import anyio
import httpx
import pytest
from joserfc import jwt
from joserfc.jwk import OctKey

from control_plane.auth.authenticator import ServiceTokenAuth
from control_plane.auth.oidc import IdpError, InvalidTokenError, OidcClient
from tests.fake_idp import ALICE, CONFIG, FakeIdp, new_key

pytestmark = pytest.mark.anyio


@pytest.fixture
def idp() -> FakeIdp:
    return FakeIdp()


@pytest.fixture
def oidc(idp: FakeIdp) -> OidcClient:
    return OidcClient(CONFIG, httpx.AsyncClient(transport=idp.transport))


async def test_access_token(idp: FakeIdp, oidc: OidcClient) -> None:
    claims = await oidc.verify_access_token(idp.token())

    assert claims["sub"] == ALICE["sub"]


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param({"aud": CONFIG.client_id}, id="ID token audience"),
        pytest.param({"aud": "someone-else"}, id="other audience"),
        pytest.param({"iss": "https://evil.test"}, id="other issuer"),
        pytest.param({"exp": int(time.time()) - 3600}, id="expired"),
        pytest.param({"exp": None}, id="no expiry"),
        pytest.param({"sub": None}, id="no subject"),
    ],
)
async def test_rejected_access_token(idp: FakeIdp, oidc: OidcClient, claims: dict) -> None:
    with pytest.raises(InvalidTokenError):
        await oidc.verify_access_token(idp.token(**claims))


async def test_token_signed_by_another_key_is_rejected(oidc: OidcClient) -> None:
    stranger = new_key("key-1")  # same kid as the IdP's key, but not its key
    claims = {"iss": CONFIG.issuer, "aud": CONFIG.audience, "sub": "x", "exp": 2**31}
    token = jwt.encode({"alg": "RS256", "kid": "key-1"}, claims, stranger)

    with pytest.raises(InvalidTokenError):
        await oidc.verify_access_token(token)


async def test_symmetric_token_is_rejected(oidc: OidcClient) -> None:
    # HS256 signed with a public value must never pass as signed by the IdP.
    claims = {"iss": CONFIG.issuer, "aud": CONFIG.audience, "sub": "x", "exp": 2**31}
    token = jwt.encode({"alg": "HS256", "kid": "key-1"}, claims, OctKey.import_key(b"k" * 32))

    with pytest.raises(InvalidTokenError):
        await oidc.verify_access_token(token)


async def test_rotated_keys_are_fetched_again(idp: FakeIdp, oidc: OidcClient) -> None:
    await oidc.verify_access_token(idp.token())
    idp.rotate_key()

    await oidc.verify_access_token(idp.token())

    assert idp.jwks_fetches == 2


async def test_unknown_keys_are_not_fetched_on_every_request(
    idp: FakeIdp, oidc: OidcClient
) -> None:
    await oidc.verify_access_token(idp.token())
    idp.rotate_key()
    await oidc.verify_access_token(idp.token())
    stranger = new_key("unknown")
    claims = {"iss": CONFIG.issuer, "aud": CONFIG.audience, "sub": "x", "exp": 2**31}

    for _ in range(3):
        with pytest.raises(InvalidTokenError):
            await oidc.verify_access_token(
                jwt.encode({"alg": "RS256", "kid": "unknown"}, claims, stranger)
            )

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
        await oidc.verify_access_token(idp.token())


async def test_service_token_is_reused_and_renewed(idp: FakeIdp, oidc: OidcClient) -> None:
    seen: list[str] = []

    def lakekeeper(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["authorization"])
        # Rejects the first token, as a service would after the IdP revoked it.
        return httpx.Response(401 if len(seen) == 1 else 200)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lakekeeper), auth=ServiceTokenAuth(oidc)
    ) as http:
        assert (await http.get("http://lakekeeper/x")).status_code == 200
        assert (await http.get("http://lakekeeper/x")).status_code == 200

    assert seen[0] != seen[1]  # renewed after the 401
    assert seen[1] == seen[2]  # then reused
    assert idp.service_tokens_issued == 2
    claims = await OidcClient(
        replace(CONFIG, audience="lakekeeper"), httpx.AsyncClient(transport=idp.transport)
    ).verify_access_token(seen[2].removeprefix("Bearer "))
    assert claims["sub"] == "service-account-ternakdata"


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

    claims = await oidc.verify_access_token(idp.token())
    assert claims["sub"] == ALICE["sub"]
    token = await oidc.service_token()
    assert token.value
    assert seen_hosts == ["http://keycloak:8080", "http://keycloak:8080", "http://keycloak:8080"]
