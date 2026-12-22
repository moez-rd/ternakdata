from collections.abc import Callable
from dataclasses import dataclass

from fastapi import APIRouter


@dataclass(frozen=True)
class Protocol:
    kind: str  # stored in collections.protocols: never rename it
    title: str
    description: str
    # The kinds of object it reads, as objects/ names them.
    objects: frozenset[str]
    # Builds its routes on the control plane's API, if it is served there. Called once the
    # app is made, so a protocol may use the services without an import cycle.
    router: Callable[[], APIRouter] | None = None
