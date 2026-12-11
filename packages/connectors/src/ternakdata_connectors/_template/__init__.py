"""Template: the line that says what the connector copies, such as "MySQL: copies the tables of
one database". Read README.md first."""

from typing import TYPE_CHECKING

from ternakdata_connectors._template.models import ExampleSettings, ExampleSource
from ternakdata_connectors.base import Connector, Options, Probe, Secret

if TYPE_CHECKING:
    from dlt.sources import DltSource


def _probe(options: Options) -> Probe[ExampleSettings]:
    # Imported here, so that the registry loads without the probe's dependencies.
    from ternakdata_connectors._template.probe import ExampleProbe

    return ExampleProbe()


def _read(
    settings: ExampleSettings, secret: str | None, source: ExampleSource, options: Options
) -> DltSource:
    # Imported here, so that the registry loads without dlt.
    from ternakdata_connectors._template.read import read

    return read(settings, secret, source, options)


EXAMPLE = Connector(
    # Stored in connections.kind: never rename it. Lowercase letters, digits and underscores.
    kind="example",
    title="Example",
    settings=ExampleSettings,
    source=ExampleSource,
    # What the connection's one secret is. Secret(..., always=False) if only some settings need one.
    secret=Secret("Password", "The user's password"),
    # check is required. Add the others only when probe.py and models.py hold up their end:
    # list_objects and sample (a method of the probe), incremental (a `cursor` on the item)
    # and merge (the `merge` mode). The contract tests check each.
    capabilities=frozenset({"check"}),
    probe=_probe,
    read=_read,
)
