"""Ternakdata's issuer: signs the tokens of every machine identity Ternakdata gives out.

The IdP proves who people are and nothing else. Machines (the control plane, runs) get
JWTs from here, which Lakekeeper trusts through OIDC discovery and the JWKS
(issuer/router.py). Each token has a `kid` header and `iss`, `sub`, `aud`, `iat`, `exp`
and `jti` claims.
"""

import time
import uuid
from collections.abc import Generator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from joserfc import jwt
from joserfc.errors import JoseError

from control_plane.issuer.keys import ALGORITHM, KeyRing, NoSigningKeyError

TOKEN_EXCHANGE = "urn:ietf:params:oauth:grant-type:token-exchange"


class InvalidTokenError(Exception):
    """A token the issuer did not sign, or no longer valid. The message is for logs."""


@dataclass(frozen=True)
class IssuedToken:
    value: str = field(repr=False)
    expires_at: datetime

    def expires_in(self, now: datetime | None = None) -> int:
        """Whole seconds until it expires."""
        return max(0, int((self.expires_at - (now or datetime.now(UTC))).total_seconds()))


class Issuer:
    def __init__(self, url: str, keys: KeyRing) -> None:
        """`url` is the issuer's identifier (`iss`): the control plane's URL as those who
        trust it reach it."""
        self.url = url.rstrip("/")
        self.keys = keys

    @property
    def token_endpoint(self) -> str:
        return f"{self.url}/oauth/token"

    def discovery(self) -> dict[str, Any]:
        """The OIDC discovery document: as much of it as those who trust the issuer use."""
        return {
            "issuer": self.url,
            "jwks_uri": f"{self.url}/.well-known/jwks.json",
            "token_endpoint": self.token_endpoint,
            "grant_types_supported": [TOKEN_EXCHANGE],
            # The subject token is the proof: no client authenticates.
            "token_endpoint_auth_methods_supported": ["none"],
        }

    def jwks(self) -> dict[str, Any]:
        """The public keys tokens are verified with."""
        return self.keys.jwks()

    def ready(self) -> bool:
        """Whether the issuer currently holds a key it can sign tokens with."""
        try:
            self.keys.signing_key()
        except NoSigningKeyError:
            return False
        return True

    def issue(
        self,
        subject: str,
        audience: str,
        lifetime: timedelta,
        claims: Mapping[str, Any] | None = None,
    ) -> IssuedToken:
        """A token for `subject` to use at `audience`, with extra `claims`."""
        if lifetime > self.keys.policy.max_token_lifetime:
            raise ValueError("A token may not outlive the issuer's longest token lifetime")
        kid, key = self.keys.signing_key()
        now = int(time.time())
        expires = now + int(lifetime.total_seconds())
        payload = {
            **(claims or {}),
            "iss": self.url,
            "sub": subject,
            "aud": audience,
            "iat": now,
            "exp": expires,
            "jti": uuid.uuid4().hex,
        }
        header = {"alg": ALGORITHM, "kid": kid, "typ": "JWT"}
        value = jwt.encode(header, payload, key)
        return IssuedToken(value, datetime.fromtimestamp(expires, UTC))

    def verify(self, token: str, audience: str) -> dict[str, Any]:
        """The claims of a token this issuer signed for `audience` that has not expired."""
        try:
            decoded = jwt.decode(token, self.keys.key_set(), algorithms=[ALGORITHM])
            jwt.JWTClaimsRegistry(
                iss={"essential": True, "value": self.url},
                aud={"essential": True, "value": audience},
                sub={"essential": True},
                exp={"essential": True},
            ).validate(decoded.claims)
        except (JoseError, ValueError) as exc:
            raise InvalidTokenError(str(exc) or type(exc).__name__) from exc
        return decoded.claims


class IssuerAuth(httpx.Auth):
    """Sends a token of the issuer for `subject` with every request, reused until shortly
    before it expires. Issuing is local: no request is made for it."""

    # Issue a new token this long before the old one expires.
    MARGIN = timedelta(minutes=1)

    def __init__(
        self,
        issuer: Issuer,
        subject: str,
        audience: str,
        lifetime: timedelta = timedelta(minutes=10),
    ) -> None:
        self._issuer = issuer
        self._subject = subject
        self._audience = audience
        self._lifetime = lifetime
        self._token: IssuedToken | None = None

    def token(self) -> str:
        now = datetime.now(UTC)
        if self._token is None or self._token.expires_at - self.MARGIN <= now:
            self._token = self._issuer.issue(self._subject, self._audience, self._lifetime)
        return self._token.value

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response]:
        request.headers["Authorization"] = f"Bearer {self.token()}"
        yield request
