"""OpenID Connect relying party: everything the control plane needs from an IdP.

Only standards are used, so any OIDC identity provider works (Keycloak, Entra ID,
Google, a university's own):

- OIDC Discovery, to find the IdP's endpoints from its issuer URL
- Authorization Code flow with PKCE, for people logging in to the console
- JWT validation against the IdP's published keys (JWKS), for ID and access tokens
- OAuth 2.0 client credentials, for the control plane's own token to other services
"""

import hmac
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import anyio
import httpx
from joserfc import jwt
from joserfc.errors import InvalidKeyIdError, JoseError
from joserfc.jwk import KeySet

from control_plane.errors import UpstreamError

# Asymmetric algorithms only: a token must be signed with a key only the IdP holds.
ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "EdDSA"]
# Clock difference tolerated between the IdP and this machine, in seconds.
LEEWAY = 60
# A token signed with an unknown key makes us fetch the keys again (the IdP rotated
# them), but at most once per this many seconds, so junk tokens cannot flood the IdP.
JWKS_REFRESH_INTERVAL = 60


@dataclass(frozen=True)
class OidcConfig:
    issuer: str
    client_id: str
    client_secret: str
    # The `aud` that access tokens for this API must carry. Differs from client_id, so
    # an ID token (whose audience is the client) is never accepted as an access token.
    audience: str
    scopes: str
    groups_claim: str
    # Optional base URL for backchannel calls (discovery, JWKS, token requests) when the
    # control plane and runners reach the IdP over a private network (for example Docker
    # Compose) while browsers and token `iss` claims use `issuer`.
    internal_url: str | None = None


@dataclass(frozen=True)
class ProviderMetadata:
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    end_session_endpoint: str | None


@dataclass(frozen=True)
class ServiceToken:
    value: str
    expires_at: float  # time.monotonic() value


class IdpError(UpstreamError):
    """The IdP is unreachable or answered in a way the standards do not allow."""


class InvalidTokenError(Exception):
    """A token was rejected. The message is for logs, not for the caller."""


class OidcClient:
    def __init__(self, config: OidcConfig, http: httpx.AsyncClient) -> None:
        self.config = config
        self._http = http
        self._metadata: ProviderMetadata | None = None
        self._metadata_lock = anyio.Lock()
        self._keys: KeySet | None = None
        self._keys_refreshed_at = float("-inf")
        self._lock = anyio.Lock()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def metadata(self) -> ProviderMetadata:
        """The IdP's endpoints, read once from its discovery document."""
        if self._metadata is not None:
            return self._metadata
        async with self._metadata_lock:
            if self._metadata is None:
                base = (self.config.internal_url or self.config.issuer).rstrip("/")
                url = base + "/.well-known/openid-configuration"
                document = await self._get_json(url)
                # Required by OIDC Discovery: guards against a document for another issuer.
                if document.get("issuer") != self.config.issuer:
                    raise IdpError(
                        f"The IdP's discovery document names issuer {document.get('issuer')!r}, "
                        f"not {self.config.issuer!r}: check OIDC_ISSUER"
                    )
                try:
                    self._metadata = ProviderMetadata(
                        authorization_endpoint=document["authorization_endpoint"],
                        token_endpoint=self._backchannel(document["token_endpoint"]),
                        jwks_uri=self._backchannel(document["jwks_uri"]),
                        end_session_endpoint=document.get("end_session_endpoint"),
                    )
                except KeyError as exc:
                    raise IdpError(f"The IdP's discovery document has no {exc.args[0]}") from None
            return self._metadata

    def _backchannel(self, url: str) -> str:
        """Rewrites a backchannel endpoint from `issuer` to `internal_url`, if configured."""
        if self.config.internal_url is None:
            return url
        issuer = self.config.issuer.rstrip("/")
        internal = self.config.internal_url.rstrip("/")
        if url.startswith(issuer + "/") or url == issuer:
            return internal + url[len(issuer) :]
        return url

    async def authorization_url(
        self, *, redirect_uri: str, state: str, nonce: str, code_challenge: str
    ) -> str:
        """Where to send the browser to log in. The IdP sends it back to redirect_uri."""
        metadata = await self.metadata()
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self.config.client_id,
                "redirect_uri": redirect_uri,
                "scope": self.config.scopes,
                "state": state,
                "nonce": nonce,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
            }
        )
        return f"{metadata.authorization_endpoint}?{query}"

    async def exchange_code(self, *, code: str, redirect_uri: str, code_verifier: str) -> str:
        """Trades the code from the login redirect for tokens. Returns the ID token."""
        tokens = await self._token_request(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": code_verifier,
            }
        )
        id_token = tokens.get("id_token")
        if not isinstance(id_token, str):
            raise IdpError("The IdP returned no ID token: is `openid` in OIDC_SCOPES?")
        return id_token

    async def verify_id_token(self, token: str, *, nonce: str) -> dict[str, Any]:
        """The claims of an ID token from this login, after every check OIDC requires."""
        claims = await self._verify(token, audience=self.config.client_id)
        # With several audiences, the token must say it was issued to us.
        if claims.get("azp", self.config.client_id) != self.config.client_id:
            raise InvalidTokenError("ID token was issued to another client (azp)")
        # Ties the token to the login this browser started, against replayed tokens.
        if not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
            raise InvalidTokenError("ID token nonce does not match the login")
        return claims

    async def verify_access_token(self, token: str) -> dict[str, Any]:
        """The claims of a bearer token sent to the API or MCP server."""
        return await self._verify(token, audience=self.config.audience)

    async def end_session_url(self, *, id_token_hint: str, post_logout_redirect_uri: str) -> str:
        """Where to send the browser to log out at the IdP as well (RP-initiated logout).

        Without an end_session_endpoint the IdP session stays, and only ours ends.
        """
        metadata = await self.metadata()
        if metadata.end_session_endpoint is None:
            return post_logout_redirect_uri
        query = urlencode(
            {
                "id_token_hint": id_token_hint,
                "client_id": self.config.client_id,
                "post_logout_redirect_uri": post_logout_redirect_uri,
            }
        )
        return f"{metadata.end_session_endpoint}?{query}"

    async def service_token(self, scope: str | None = None) -> ServiceToken:
        """A token for the control plane itself (client credentials), to call other services."""
        form = {"grant_type": "client_credentials"}
        if scope:
            form["scope"] = scope
        started = time.monotonic()
        tokens = await self._token_request(form)
        value = tokens.get("access_token")
        if not isinstance(value, str):
            raise IdpError("The IdP returned no access token for the client credentials grant")
        expires_in = tokens.get("expires_in")
        lifetime = expires_in if isinstance(expires_in, int | float) else 300
        return ServiceToken(value=value, expires_at=started + lifetime)

    async def _verify(self, token: str, *, audience: str) -> dict[str, Any]:
        keys = await self._signing_keys()
        try:
            try:
                decoded = jwt.decode(token, keys, algorithms=ALGORITHMS)
            except InvalidKeyIdError:
                # Maybe the IdP rotated its keys since we fetched them.
                keys = await self._signing_keys(refresh=True)
                decoded = jwt.decode(token, keys, algorithms=ALGORITHMS)
            jwt.JWTClaimsRegistry(
                leeway=LEEWAY,
                iss={"essential": True, "value": self.config.issuer},
                aud={"essential": True, "value": audience},
                sub={"essential": True},
                exp={"essential": True},
            ).validate(decoded.claims)
        except JoseError as exc:
            raise InvalidTokenError(str(exc)) from exc
        if not isinstance(decoded.claims["sub"], str):
            raise InvalidTokenError("Token subject is not a string")
        return decoded.claims

    async def _signing_keys(self, *, refresh: bool = False) -> KeySet:
        async with self._lock:
            may_refresh = time.monotonic() - self._keys_refreshed_at >= JWKS_REFRESH_INTERVAL
            if refresh and may_refresh:
                self._keys_refreshed_at = time.monotonic()
            if self._keys is None or (refresh and may_refresh):
                metadata = await self.metadata()
                document = await self._get_json(metadata.jwks_uri)
                try:
                    self._keys = KeySet.import_key_set(document)  # ty: ignore[invalid-argument-type]
                except (JoseError, KeyError, TypeError, ValueError) as exc:
                    raise IdpError(f"The IdP published keys we cannot read: {exc}") from exc
            return self._keys

    async def _token_request(self, form: dict[str, str]) -> dict[str, Any]:
        metadata = await self.metadata()
        try:
            response = await self._http.post(
                metadata.token_endpoint,
                data=form,
                # client_secret_basic: supported by every IdP that issues client secrets.
                auth=(self.config.client_id, self.config.client_secret),
            )
        except httpx.HTTPError as exc:
            raise IdpError(f"The IdP is unreachable ({type(exc).__name__})") from exc
        body = _json(response)
        if response.status_code != httpx.codes.OK:
            # RFC 6749 errors: {"error": "invalid_grant", "error_description": "..."}
            error = body.get("error_description") or body.get("error") or response.reason_phrase
            raise IdpError(f"The IdP refused the token request ({response.status_code}): {error}")
        return body

    async def _get_json(self, url: str) -> dict[str, Any]:
        try:
            response = await self._http.get(url)
        except httpx.HTTPError as exc:
            raise IdpError(f"The IdP is unreachable at {url} ({type(exc).__name__})") from exc
        if response.status_code != httpx.codes.OK:
            raise IdpError(f"The IdP answered {response.status_code} for {url}")
        return _json(response)


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}
