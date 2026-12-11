"""What the ingest runner does with a source: a dlt source, with one resource for each item."""

from dlt.sources import DltSource

from ternakdata_connectors._template.models import ExampleSettings, ExampleSource
from ternakdata_connectors.base import Options


def read(
    settings: ExampleSettings, secret: str | None, source: ExampleSource, options: Options
) -> DltSource:
    """Each resource is named as its item, so its table is. Set each one's primary key,
    incremental cursor and write disposition from its item (see ternakdata_connectors.types)."""
    raise NotImplementedError
