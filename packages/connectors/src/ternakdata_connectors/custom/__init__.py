"""Custom connections: settings and a secret that only code reads, for a Python ingestion
of a system no connector covers. No connector reads them, so there is nothing to check,
list or sample."""

from ternakdata_connectors.base import Connector, Options, Probe, Secret, UnsupportedError
from ternakdata_connectors.custom.models import CustomSettings


class CustomProbe(Probe[CustomSettings]):
    async def check(self, settings: CustomSettings, secret: str | None, /) -> None:
        raise UnsupportedError("check a custom connection: only the code that uses it knows how")


def _probe(options: Options) -> Probe[CustomSettings]:
    return CustomProbe()


CUSTOM = Connector(
    kind="custom",
    title="Custom",
    settings=CustomSettings,
    secret=Secret(
        "Secret",
        "Given to the code as secret: a token, a password, or several as JSON. None without one",
        always=False,
    ),
    capabilities=frozenset(),
    probe=_probe,
)
