"""MySQL and MariaDB: copies the tables of one database."""

from typing import TYPE_CHECKING

from ternakdata_connectors.base import Connector, Options, Probe, Secret
from ternakdata_connectors.mysql.models import MysqlSettings, MysqlSource

if TYPE_CHECKING:
    from dlt.sources import DltSource


def _probe(options: Options) -> Probe[MysqlSettings]:
    from ternakdata_connectors.mysql.probe import MysqlProbe

    return MysqlProbe()


def _read(
    settings: MysqlSettings, secret: str | None, source: MysqlSource, options: Options
) -> DltSource:
    from ternakdata_connectors.mysql.read import read

    return read(settings, secret, source, options)


MYSQL = Connector(
    kind="mysql",
    title="MySQL / MariaDB",
    settings=MysqlSettings,
    source=MysqlSource,
    # Use a user that may only read, on the tables to copy.
    secret=Secret("Password", "The user's password"),
    capabilities=frozenset({"check", "list_objects", "incremental", "merge"}),
    probe=_probe,
    read=_read,
)
