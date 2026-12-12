"""Bootstraps Lakekeeper as the control plane, which makes it Lakekeeper's first admin.

Lakekeeper starts after the control plane (it needs the issuer's keys), so this runs in
the background and tries again until Lakekeeper answers.
"""

import logging

import anyio
import httpx

logger = logging.getLogger(__name__)

INFO_PATH = "/management/v1/info"
BOOTSTRAP_PATH = "/management/v1/bootstrap"


async def bootstrap(http: httpx.AsyncClient, wait: float = 2, max_wait: float = 30) -> None:
    """Returns once Lakekeeper is bootstrapped, by this call or before it. `http` signs
    in as the control plane."""
    while True:
        try:
            if await _bootstrapped(http):
                logger.info("Lakekeeper is bootstrapped")
                return
            # As operator, not admin: an admin manages projects but cannot reach data,
            # and the control plane also lists namespaces and tables.
            response = await http.post(
                BOOTSTRAP_PATH,
                json={"accept-terms-of-use": True, "is-operator": True, "user-type": "application"},
            )
            # Another control plane may have bootstrapped it meanwhile.
            if response.is_success or await _bootstrapped(http):
                logger.info("Lakekeeper is bootstrapped")
                return
            reason = f"{response.status_code} {response.text[:200]}"
        except httpx.HTTPError as exc:
            reason = type(exc).__name__
        logger.info("Lakekeeper cannot be bootstrapped yet (%s): trying again", reason)
        await anyio.sleep(wait)
        wait = min(wait * 2, max_wait)


async def _bootstrapped(http: httpx.AsyncClient) -> bool:
    response = await http.get(INFO_PATH)
    try:
        return response.is_success and response.json().get("bootstrapped") is True
    except ValueError, AttributeError:
        return False
