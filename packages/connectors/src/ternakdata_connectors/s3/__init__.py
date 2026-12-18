"""S3-compatible storage: copies the files of one bucket, by prefix and glob, into a volume."""

from typing import TYPE_CHECKING

from ternakdata_connectors.base import Connector, Options, Probe, Secret
from ternakdata_connectors.s3.models import S3Settings, S3Source

if TYPE_CHECKING:
    from dlt.sources import DltSource


def _probe(options: Options) -> Probe[S3Settings]:
    from ternakdata_connectors.s3.probe import S3Probe

    return S3Probe(allow_private=options.allow_private)


def _read(
    settings: S3Settings, secret: str | None, source: S3Source, options: Options
) -> DltSource:
    from ternakdata_connectors.s3.read import read

    return read(settings, secret, source, options)


S3 = Connector(
    kind="s3",
    title="S3-compatible storage",
    settings=S3Settings,
    source=S3Source,
    secret=Secret("Secret access key", "The secret of the access key"),
    capabilities=frozenset({"check", "list_objects", "sample"}),
    reads="files",
    probe=_probe,
    read=_read,
)
