"""Reads the files of an S3-compatible bucket with dlt's filesystem resource, on s3fs.

Each item is a resource of dlt's file items (path, size, modification time), whose bytes
are read when asked for, with the object's `etag` added. Which files an item has is decided
by S3Files.matches, as in the probe, so a run copies the files that trying the item showed.
"""

from typing import Any
from urllib.parse import urlsplit

import dlt
from dlt.sources import DltSource
from dlt.sources.filesystem import filesystem
from s3fs import S3FileSystem

from ternakdata_connectors.base import Options
from ternakdata_connectors.rest_api.read import check_public
from ternakdata_connectors.s3.models import S3Files, S3Settings, S3Source


def read(
    settings: S3Settings, secret: str | None, s3_source: S3Source, options: Options
) -> DltSource:
    if not options.allow_private:
        check_public(urlsplit(settings.endpoint()).hostname or "")
    files = file_system(settings, secret)

    @dlt.source(name="s3")
    def bucket() -> Any:
        return [_resource(files, settings.bucket, item) for item in s3_source.files]

    return bucket()


def file_system(settings: S3Settings, secret: str | None) -> S3FileSystem:
    """The bucket's file system: its own credentials, nothing read from ~/.aws or AWS_*."""
    return S3FileSystem(
        key=settings.access_key_id,
        secret=secret or "",
        endpoint_url=settings.endpoint_url,
        client_kwargs={"region_name": settings.region},
        config_kwargs={
            "s3": {"addressing_style": settings.addressing},
            # Only where S3 requires them, which S3-compatible services all accept.
            "request_checksum_calculation": "when_required",
            "response_checksum_validation": "when_required",
        },
        # Each run lists the bucket as it is now.
        use_listings_cache=False,
        skip_instance_cache=True,
    )


def _resource(files: S3FileSystem, bucket: str, item: S3Files) -> Any:
    folder = f"{bucket}/{item.prefix}".rstrip("/")
    found = filesystem(bucket_url=f"s3://{folder}", credentials=files, file_glob="**")
    etags: dict[str, str] = {}

    def with_etag(file: Any) -> Any:
        # dlt's file items have no etag: one more listing of the folder gives every one.
        if not etags:
            listed = files.find(folder, detail=True)
            etags.update({key: info.get("ETag", "").strip('"') for key, info in listed.items()})
        file["etag"] = etags.get(file["file_url"].removeprefix("s3://"), "")
        return file

    return (
        found.add_filter(lambda file: item.matches(file["relative_path"]))
        .add_map(with_etag)
        .with_name(item.name)
    )
