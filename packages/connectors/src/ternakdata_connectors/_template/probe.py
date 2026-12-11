"""What the control plane does with a connection. Keep dlt out: it is not installed there."""

from ternakdata_connectors._template.models import ExampleSettings
from ternakdata_connectors.base import Probe


class ExampleProbe(Probe[ExampleSettings]):
    async def check(self, settings: ExampleSettings, secret: str | None, /) -> None:
        """Connect and sign in. Raise SourceError, with a message that is safe to show, for
        whatever goes wrong: the host does not answer, the credentials are refused. Never put
        the secret in a message.

        With the list_objects or sample capability, also override that method."""
        raise NotImplementedError
