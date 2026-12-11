"""REST APIs: copies the JSON resources of one API, with its auth and paging."""

from typing import TYPE_CHECKING

from ternakdata_connectors.base import Connector, Options, Probe, Secret
from ternakdata_connectors.rest_api.models import RestApiSettings, RestApiSource

if TYPE_CHECKING:
    from dlt.sources import DltSource


def _probe(options: Options) -> Probe[RestApiSettings]:
    from ternakdata_connectors.rest_api.probe import RestApiProbe

    return RestApiProbe(allow_private=options.allow_private)


def _read(
    settings: RestApiSettings, secret: str | None, source: RestApiSource, options: Options
) -> DltSource:
    from ternakdata_connectors.rest_api.read import read

    return read(settings, secret, source, options)


REST_API = Connector(
    kind="rest_api",
    title="REST API",
    settings=RestApiSettings,
    source=RestApiSource,
    secret=Secret(
        "Secret",
        "The token, API key, password or client secret, as auth says. None without auth",
        always=False,
    ),
    capabilities=frozenset({"check", "sample", "incremental", "merge"}),
    probe=_probe,
    read=_read,
)
