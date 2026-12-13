"""Going offline once the code is fetched, when the orchestrator starts the runner with
--offline-after-fetch: the run may reach the internet only to fetch its code (the Git
repository, dbt packages), and none of that code runs before the run is offline.

The runner says on stdout that it has fetched (FETCHED). The orchestrator then moves its
container to a network without the internet, which the runner sees as its network
interfaces being replaced, and waits for.
"""

import os
import time
from collections.abc import Callable
from pathlib import Path

FETCHED = '{"event": "fetched"}'
NETWORK_INTERFACES = Path("/sys/class/net")
# Seconds the orchestrator has to take the run off the internet.
TIMEOUT = 60


class StillOnline(Exception):
    """The run was not taken off the internet. The message is safe to show."""


def interfaces(path: Path = NETWORK_INTERFACES) -> set[str]:
    """The network interfaces of the container, loopback aside."""
    try:
        return set(os.listdir(path)) - {"lo"}
    except OSError:
        return set()


def go_offline(
    say: Callable[[str], None], *, path: Path = NETWORK_INTERFACES, timeout: float = TIMEOUT
) -> None:
    """Says the code is fetched, then waits until every interface the run had is gone and
    another one is there: the network without the internet.

    Raises StillOnline when that does not happen within `timeout` seconds.
    """
    before = interfaces(path)
    say(FETCHED)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        now = interfaces(path)
        if now and not now & before:
            return
        time.sleep(0.2)
    raise StillOnline(f"The run was not taken off the internet within {timeout:.0f} seconds")
