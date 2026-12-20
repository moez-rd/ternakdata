"""Copies a source's files into a folder of a volume.

Each item of the source is a set of files, copied into a folder of its name below the
target's folder, with their paths. A run copies only files new or changed since their
copy was written, so nothing needs to be kept between runs: the copies are the state.

The runner holds no storage key. Its S3 client sends every request unsigned to the
control plane's volume signer (Iceberg's S3 remote signer), with the renewed run token,
and sends it on with the headers the signer gives: the signer signs only requests within
the volumes of the token's catalog.
"""

import logging
import shutil
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

import requests
from botocore import UNSIGNED
from botocore.awsrequest import AWSRequest
from s3fs import S3FileSystem

from dlt_runner.spec import FilesCopied, RunSpec, VolumeFolder, VolumeTarget
from dlt_runner.tokens import renewing
from ternakdata_connectors.base import Options
from ternakdata_connectors.registry import connector

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 30.0
# Read and written in parts of this size, so a large file never sits in memory whole.
CHUNK = 8 * 1024 * 1024


@dataclass(frozen=True)
class Copy:
    """What the listing of a volume folder tells of a copy."""

    etag: str
    size: int
    modified_at: datetime


def copy_files(spec: RunSpec) -> tuple[list[FilesCopied], str | None]:
    """Copies the run's files. Returns how each item went and, if any file failed, why."""
    target = spec.target
    assert isinstance(target, VolumeTarget)
    secret = spec.secret.get_secret_value() if spec.secret is not None else None
    source = connector(spec.kind).read_source(
        spec.settings, secret, spec.source, Options(allow_private=spec.allow_private)
    )
    with renewing(target.auth) as token:
        volume = signed_file_system(target, token)
        results: list[FilesCopied] = []
        first_failure: str | None = None
        for name in spec.names:
            result, failure = _copy_item(
                volume, target, name, source.resources[name], spec.full_refresh
            )
            results.append(result)
            first_failure = first_failure or failure
    failed = sum(result.failed for result in results)
    if not failed:
        return results, None
    total = sum(result.copied + result.skipped + result.failed for result in results)
    return results, f"{failed} of {total} files could not be copied. First: {first_failure}"


def _copy_item(
    volume: S3FileSystem, target: VolumeTarget, name: str, files: Any, everything: bool
) -> tuple[FilesCopied, str | None]:
    folder = f"{target.bucket}/{target.prefix}{name}/"
    copies = _copies(volume, folder)
    copied = skipped = failed = 0
    first_failure: str | None = None
    for file in files:
        path = file["relative_path"]
        if not everything and up_to_date(copies.get(path), file):
            skipped += 1
            continue
        try:
            # The bytes as they are: dlt would unzip a gzip file otherwise.
            reading = file.open(compression="disable")
            with reading as read, volume.open(f"{folder}{path}", "wb") as write:
                shutil.copyfileobj(read, write, CHUNK)
        except Exception as error:
            failed += 1
            reason = f"{name}/{path}: {type(error).__name__}: {_first_line(error)}"
            logger.warning("could not copy %s", reason)
            first_failure = first_failure or reason
            continue
        copied += 1
    logger.info("%s: %d copied, %d up to date, %d failed", name, copied, skipped, failed)
    return FilesCopied(name=name, copied=copied, skipped=skipped, failed=failed), first_failure


def up_to_date(copy: Copy | None, file: Any) -> bool:
    """Whether the copy needs no new copy of the file: it holds the same bytes (the same
    etag), or it was written after the file last changed and has its size. Etags of files
    uploaded in parts differ from a copy's, so the time decides those."""
    if copy is None:
        return False
    if file.get("etag") and copy.etag == file["etag"]:
        return True
    return copy.size == file.get("size_in_bytes") and copy.modified_at >= file["modification_date"]


def _copies(volume: S3FileSystem, folder: str) -> dict[str, Copy]:
    """The copies in a volume folder, by their path below it."""
    found: dict[str, Any] = volume.find(folder, detail=True)
    return {
        key.removeprefix(folder): Copy(
            etag=str(info.get("ETag", "")).strip('"'),
            size=int(info.get("size", 0)),
            modified_at=info["LastModified"],
        )
        for key, info in found.items()
        if info.get("type") == "file"
    }


def signed_file_system(folder: VolumeFolder, token: CurrentToken) -> S3FileSystem:
    """An S3 client whose every request the volume signer signs."""
    volume = S3FileSystem(
        client_kwargs={"endpoint_url": folder.endpoint, "region_name": folder.region},
        # The signer signs path-style requests only.
        config_kwargs={"signature_version": UNSIGNED, "s3": {"addressing_style": "path"}},
        use_listings_cache=False,
        skip_instance_cache=True,
    )
    signer = RemoteSigner(folder.signer_uri, token)
    volume.s3.meta.events.register_last("before-sign.s3", signer, unique_id="volume-signer")
    return volume


class CurrentToken(Protocol):
    """The run token as renewed now: a RunToken."""

    @property
    def value(self) -> str: ...


class RemoteSigner:
    """botocore's before-sign hook: has the volume signer sign each request, as Iceberg's
    S3 remote signer asks it."""

    def __init__(self, signer_uri: str, token: CurrentToken) -> None:
        self.url = f"{signer_uri.rstrip('/')}/v1/aws/s3/sign"
        self.token = token
        self.session = requests.Session()

    def __call__(self, request: AWSRequest, **_: Any) -> None:
        body = {
            "method": request.method,
            "region": request.context.get("client_region"),
            "uri": request.url,
            "headers": {key: [value] for key, value in request.headers.items()},
        }
        response = self.session.post(
            self.url,
            json=body,
            headers={"Authorization": f"Bearer {self.token.value}"},
            timeout=TIMEOUT_SECONDS,
        )
        if response.status_code != 200:
            raise SignRefused(_signer_error(response))
        signed = response.json()
        for name, values in signed["headers"].items():
            if name in request.headers:
                del request.headers[name]
            request.headers[name] = ", ".join(values)
        request.url = signed["uri"]


class SignRefused(Exception):
    """The volume signer would not sign a request."""


def _signer_error(response: requests.Response) -> str:
    try:
        message = response.json()["error"]["message"]
    except ValueError, KeyError, TypeError:
        message = response.reason
    return f"the volume signer refused (HTTP {response.status_code}): {message}"


def _first_line(error: BaseException) -> str:
    lines = str(error).strip().splitlines()
    return lines[0] if lines else ""
