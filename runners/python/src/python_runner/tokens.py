"""Run tokens: how Spark signs in to the catalog server while a run lasts.

Each catalog of the spec comes with a short-lived run token and the control plane's
token exchange (RFC 8693). Spark loads a catalog when a statement first names it, with
the token in the session's settings at that moment, and from then on renews that
catalog's token itself, by the same exchange. Until then, a background thread per
catalog trades the token for a new one before it expires and puts it in the settings, so
a catalog loaded late in the run still starts with a valid token. The control plane
stops renewing once the run has ended or been cancelled.
"""

import base64
import json
import logging
import threading
import time
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from python_runner.spec import CatalogAuth

logger = logging.getLogger(__name__)

TOKEN_EXCHANGE = "urn:ietf:params:oauth:grant-type:token-exchange"
ACCESS_TOKEN = "urn:ietf:params:oauth:token-type:access_token"
# Renew when this share of a token's lifetime is left.
RENEW_AT = 0.25
RETRY_SECONDS = 5.0
TIMEOUT_SECONDS = 30.0

# Called with each new token.
OnRenew = Callable[[str], None]


class RenewalRefused(Exception):
    """The control plane will not renew the token: the run ended, or the token expired."""


class RunToken:
    """A run token that a background thread keeps renewed."""

    def __init__(self, auth: CatalogAuth, on_renew: OnRenew | None = None) -> None:
        self.exchange_url = auth.exchange_url
        self._value = auth.token.get_secret_value()
        self._on_renew = on_renew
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
                raise RenewalRefused(_error_description(error)) from None
            raise
        token = answer["access_token"]
        if not isinstance(token, str):
            raise ValueError("the token exchange answered without an access token")
        with self._lock:
            self._value = token
        if self._on_renew is not None:
            self._on_renew(token)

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


@contextmanager
def renewing(
    auths: Mapping[str, CatalogAuth], publish: Callable[[str, str], None]
) -> Generator[dict[str, RunToken]]:
    """Keeps each catalog's run token renewed in the background while the block runs, and
    calls publish(catalog name, new token) after each renewal."""
    tokens = {
        name: RunToken(auth, lambda token, name=name: _publish(publish, name, token))
        for name, auth in auths.items()
    }
    for token in tokens.values():
        token.start()
    try:
        yield tokens
    finally:
        for token in tokens.values():
            token.stop()


def _publish(publish: Callable[[str, str], None], name: str, token: str) -> None:
    try:
        publish(name, token)
    except Exception as error:
        # The token is renewed all the same; the next renewal tries again.
        logger.warning("could not hand the renewed token of catalog %s to Spark: %s", name, error)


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
