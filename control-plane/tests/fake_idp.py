"""An OpenID Connect provider in memory, for testing the control plane against the standards.

It speaks only what any IdP speaks (discovery, JWKS, the token endpoint), so passing
tests mean Ternakdata follows OIDC, not that it fits one product.
"""

import base64
import hashlib
import time
import uuid
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
from joserfc import jwt
from joserfc.jwk import RSAKey

from control_plane.auth.oidc import OidcConfig

ISSUER = "https://idp.test/realms/ternakdata"
CONFIG = OidcConfig(
    issuer=ISSUER,
    client_id="ternakdata",
    client_secret="client-secret",
    audience="ternakdata-api",
    scopes="openid profile email",
    groups_claim="groups",
)
ALICE = {
    "sub": "user-alice",
    "preferred_username": "alice",
    "name": "Alice Analyst",
    "email": "alice@example.com",
    "email_verified": True,
    "groups": ["analysts"],
}
BOB = {
    "sub": "user-bob",
    "preferred_username": "bob",
    "name": "Bob Builder",
    "email": "bob@example.com",
    "email_verified": True,
    "groups": ["data-engineers"],
}


def new_key(kid: str) -> RSAKey:
    return RSAKey.generate_key(2048, parameters={"kid": kid, "use": "sig", "alg": "RS256"})


class FakeIdp:
    def __init__(self) -> None:
        self.key = new_key("key-1")
        # Authorization codes handed out by `login`: code → what the login asked for.
        self.codes: dict[str, dict[str, Any]] = {}
        self.discovery_fetches = 0
        self.jwks_fetches = 0
        self.service_tokens_issued = 0
        self.down = False
        self.transport = httpx.MockTransport(self._handle)

    def rotate_key(self) -> None:
        self.key = new_key(f"key-{time.monotonic_ns()}")

    def login(self, authorization_url: str, claims: dict[str, Any] | None = None) -> str:
        """The user logs in at the IdP: returns the code it sends back to the client."""
        query = {k: v[0] for k, v in parse_qs(urlsplit(authorization_url).query).items()}
        assert query["response_type"] == "code"
        assert query["client_id"] == CONFIG.client_id
        assert query["code_challenge_method"] == "S256"
        code = f"code-{len(self.codes)}"
        self.codes[code] = {
            "nonce": query["nonce"],
            "challenge": query["code_challenge"],
            "redirect_uri": query["redirect_uri"],
            "claims": claims or ALICE,
        }
        return code

    def token(self, **claims: Any) -> str:
        """A token signed by this IdP: an access token for the API unless claims say otherwise."""
        now = int(time.time())
        payload = {"iss": ISSUER, "aud": CONFIG.audience, "iat": now, "exp": now + 300, **ALICE}
        payload["jti"] = uuid.uuid4().hex  # every token differs, as with a real IdP
        payload.update(claims)
        payload = {k: v for k, v in payload.items() if v is not None}
        return jwt.encode({"alg": "RS256", "kid": self.key.kid}, payload, self.key)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("IdP is down", request=request)
        path = request.url.path.removeprefix(urlsplit(ISSUER).path)
        if path == "/.well-known/openid-configuration":
            self.discovery_fetches += 1
            return httpx.Response(
                200,
                json={
                    "issuer": ISSUER,
                    "authorization_endpoint": f"{ISSUER}/protocol/openid-connect/auth",
                    "token_endpoint": f"{ISSUER}/protocol/openid-connect/token",
                    "jwks_uri": f"{ISSUER}/protocol/openid-connect/certs",
                    "end_session_endpoint": f"{ISSUER}/protocol/openid-connect/logout",
                },
            )
        if path == "/protocol/openid-connect/certs":
            self.jwks_fetches += 1
            return httpx.Response(200, json={"keys": [self.key.as_dict(private=False)]})
        if path == "/protocol/openid-connect/token":
            return self._token_endpoint(request)
        return httpx.Response(404)

    def _token_endpoint(self, request: httpx.Request) -> httpx.Response:
        expected = base64.b64encode(f"{CONFIG.client_id}:{CONFIG.client_secret}".encode())
        if request.headers.get("authorization") != f"Basic {expected.decode()}":
            return httpx.Response(401, json={"error": "invalid_client"})
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        if form["grant_type"] == "client_credentials":
            self.service_tokens_issued += 1
            token = self.token(
                aud="lakekeeper",
                sub="service-account-ternakdata",
                preferred_username="service-account-ternakdata",
            )
            return httpx.Response(200, json={"access_token": token, "expires_in": 300})

        login = self.codes.pop(form.get("code", ""), None)
        if login is None:
            return httpx.Response(
                400, json={"error": "invalid_grant", "error_description": "Code not valid"}
            )
        digest = hashlib.sha256(form["code_verifier"].encode()).digest()
        if base64.urlsafe_b64encode(digest).rstrip(b"=").decode() != login["challenge"]:
            return httpx.Response(
                400,
                json={"error": "invalid_grant", "error_description": "PKCE verification failed"},
            )
        if form["redirect_uri"] != login["redirect_uri"]:
            return httpx.Response(
                400, json={"error": "invalid_grant", "error_description": "Incorrect redirect_uri"}
            )
        id_token = self.token(
            aud=CONFIG.client_id, azp=CONFIG.client_id, nonce=login["nonce"], **login["claims"]
        )
        return httpx.Response(200, json={"id_token": id_token, "access_token": "opaque"})
