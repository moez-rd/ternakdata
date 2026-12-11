"""PostgreSQL: copies the tables of one schema."""

from typing import TYPE_CHECKING

from ternakdata_connectors.base import Connector, Options, Probe, Secret
from ternakdata_connectors.postgres.models import PostgresSettings, PostgresSource

if TYPE_CHECKING:
    from dlt.sources import DltSource


def _probe(options: Options) -> Probe[PostgresSettings]:
    from ternakdata_connectors.postgres.probe import PostgresProbe

    return PostgresProbe()


def _read(
    settings: PostgresSettings, secret: str | None, source: PostgresSource, options: Options
) -> DltSource:
    from ternakdata_connectors.postgres.read import read

    return read(settings, secret, source, options)


POSTGRES = Connector(
    kind="postgres",
    title="PostgreSQL",
    settings=PostgresSettings,
    source=PostgresSource,
    # Use a user that may only read, on the tables to copy.
    secret=Secret("Password", "The user's password"),
    capabilities=frozenset({"check", "list_objects", "incremental", "merge"}),
    probe=_probe,
    read=_read,
)
