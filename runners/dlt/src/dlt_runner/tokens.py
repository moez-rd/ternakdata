"""The run token: how the runner signs in to the catalog server while a run lasts.

The spec carries a short-lived run token and the control plane's token exchange. A
background thread trades the token for a new one before it expires, for as long as the
run lasts, so a catalog dlt opens late in the run still gets a valid token. The control
plane stops renewing once the run has ended or been cancelled.
"""

import base64
import json
import logging
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from pyiceberg.catalog.rest.auth import AuthManager

from dlt_runner.spec import CatalogAuth

logger = logging.getLogger(__name__)

TOKEN_EXCHANGE = "urn:ietf:params:oauth:grant-type:token-exchange"
ACCESS_TOKEN = "urn:ietf:params:oauth:token-type:access_token"
# Renew when this share of a token's lifetime is left.
RENEW_AT = 0.25
RETRY_SECONDS = 5.0
TIMEOUT_SECONDS = 30.0


class RenewalRefused(Exception):
    """The control plane will not renew the token: the run ended, or the token expired."""


class RunToken:
    """A run token that a background thread keeps renewed."""

    def __init__(self, auth: CatalogAuth) -> None:
        self.exchange_url = auth.exchange_url
        self._value = auth.token.get_secret_value()
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._keep_renewing, daemon=True)

    @property
    def value(self) -> str:
        with self._lock:
            return self._value

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        self._thread.join(timeout=TIMEOUT_SECONDS)

    def renew(self) -> None:
        """Trades the current token for a new one. Raises RenewalRefused when the control
        plane refuses, OSError or ValueError when it cannot be reached or answers badly."""
        body = urlencode(
            {
                "grant_type": TOKEN_EXCHANGE,
                "subject_token": self.value,
                "subject_token_type": ACCESS_TOKEN,
            }
        ).encode()
        request = Request(
            self.exchange_url,
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        try:
            with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                answer = json.load(response)
        except HTTPError as error:
            if error.code == 400:
                reason = _error_description(error)
                raise RenewalRefused(reason) from None
            raise
        token = answer["access_token"]
        if not isinstance(token, str):
            raise ValueError("the token exchange answered without an access token")
        with self._lock:
            self._value = token

    def _keep_renewing(self) -> None:
        while not self._stopped.wait(self._seconds_to_renewal()):
            try:
                self.renew()
            except RenewalRefused as refused:
                logger.error("the run token is no longer renewed: %s", refused)
                return
            except (OSError, ValueError, KeyError) as error:
                left = _claims(self.value)["exp"] - time.time()
                if left <= 0:
                    logger.error("the run token expired before it could be renewed: %s", error)
                    return
                logger.warning("could not renew the run token, retrying: %s", error)
                if self._stopped.wait(min(RETRY_SECONDS, left)):
                    return

    def _seconds_to_renewal(self) -> float:
        claims = _claims(self.value)
        lifetime = claims["exp"] - claims["iat"]
        return max(0.0, claims["exp"] - lifetime * RENEW_AT - time.time())


_current: RunToken | None = None


@contextmanager
def renewed(auth: CatalogAuth) -> Generator[RunToken]:
    """Keeps a run token renewed in the background while the block runs."""
    token = RunToken(auth)
    token.start()
    try:
        yield token
    finally:
        token.stop()


@contextmanager
def renewing(auth: CatalogAuth) -> Generator[RunToken]:
    """Keeps the run token of the run's target renewed in the background for this run, and
    hands it to RunTokenAuth."""
    global _current
    with renewed(auth) as token:
        _current = token
        try:
            yield token
        finally:
            _current = None


class RunTokenAuth(AuthManager):
    """PyIceberg's authentication for the catalog server, and for the requests it signs:
    the run token as renewed now. Named in the catalog config as `auth.impl`."""

    def auth_header(self) -> str:
        if _current is None:
            raise RuntimeError("no run token: open the catalog inside renewing()")
        return f"Bearer {_current.value}"


def _claims(token: str) -> dict[str, float]:
    """exp and iat of a JWT, read without checking the signature: the runner only needs to
    know when to renew. The catalog server checks the token."""
    payload = token.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    return {"exp": float(claims["exp"]), "iat": float(claims["iat"])}


def _error_description(error: HTTPError) -> str:
    try:
        answer = json.load(error)
    except ValueError:
        return f"HTTP {error.code}"
    return str(answer.get("error_description") or answer.get("error") or f"HTTP {error.code}")
