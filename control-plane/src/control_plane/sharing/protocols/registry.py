"""Every sharing protocol, by kind. Adding one is a module and a line in PROTOCOLS."""

import operator
from typing import TYPE_CHECKING, Any, Literal

from control_plane.sharing.protocols.base import Protocol
from control_plane.sharing.protocols.http import HTTP

PROTOCOLS: dict[str, Protocol] = {protocol.kind: protocol for protocol in [HTTP]}

if TYPE_CHECKING:
    ProtocolKind = str
else:
    ProtocolKind: Any = operator.getitem(Literal, tuple(PROTOCOLS))
