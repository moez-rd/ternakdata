"""volume:// paths for pandas, and anything else that opens paths with fsspec:
volume://<catalog>/<namespace>/<volume>/<path>, the files of the volumes of the run's
catalogs, as Spark's volume file system (runners/volume-fs) has them.

fsspec finds this file system by its entry point (fsspec.specs), so a path is enough:
pd.read_csv("volume://raw/landing/uploads/orders.csv").

The run holds no storage key. As for Spark, the control plane's volume signer says where
a volume's files are, and signs each S3 request, with the run token of the volume's
catalog: a reader's token signs reads only. Paths, listings and errors show logical paths.
"""

import shutil
import threading
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote

import requests
from botocore import UNSIGNED
from botocore.awsrequest import AWSRequest
from fsspec.spec import AbstractFileSystem
from s3fs import S3FileSystem

TIMEOUT_SECONDS = 30.0
# Copied in parts of this size, so a large file never sits in memory whole.
CHUNK = 8 * 1024 * 1024


class CurrentToken(Protocol):
    """A run token as renewed now: a RunToken."""

    @property
    def value(self) -> str: ...


class Tokens(Protocol):
    def token(self, catalog: str) -> CurrentToken: ...


@dataclass(frozen=True)
class Location:
    """Where a volume's files are: keys under `prefix` (ending in /) in `bucket`."""

    bucket: str
    prefix: str
    endpoint: str
    region: str


@dataclass(frozen=True)
class Place:
    """A logical path, and where its file is."""

    files: S3FileSystem  # signed with the run token of the volume's catalog
    location: Location
    volume: str  # <catalog>/<namespace>/<volume>
    key: str  # the path within the volume; empty for the volume itself

    @property
    def s3_path(self) -> str:
        return f"{self.location.bucket}/{self.location.prefix}{self.key}".rstrip("/")

    def logical(self, s3_path: str) -> str:
        key = s3_path.removeprefix(f"{self.location.bucket}/{self.location.prefix}")
        return f"{self.volume}/{key}".rstrip("/")


class VolumeFileSystem(AbstractFileSystem):
    protocol = "volume"
    root_marker = ""

    def __init__(
        self, *, signer_uri: str | None = None, tokens: Tokens | None = None, **kwargs: Any
    ) -> None:
        """`signer_uri` and `tokens` are the run's unless given (in tests)."""
        super().__init__(**kwargs)
        if signer_uri is None or tokens is None:
            from python_runner.context import current

            run = current()
            signer_uri = signer_uri or run.context.spark.volume_signer_uri
            tokens = tokens or run
        self.signer_uri = signer_uri.rstrip("/")
        self.tokens = tokens
        self._lock = threading.Lock()
        self._locations: dict[str, Location] = {}
        self._clients: dict[tuple[str, str, str], S3FileSystem] = {}

    @classmethod
    def _strip_protocol(cls, path: Any) -> Any:
        if isinstance(path, list):
            return [cls._strip_protocol(p) for p in path]
        return str(path).removeprefix("volume://").strip("/")

    def ls(self, path: str, detail: bool = True, **kwargs: Any) -> list[Any]:
        place = self._place(path)
        found = [self._entry(place, entry) for entry in place.files.ls(place.s3_path, detail=True)]
        return found if detail else [entry["name"] for entry in found]

    def info(self, path: str, **kwargs: Any) -> dict[str, Any]:
        place = self._place(path)
        if not place.key:
            # A volume is always there, empty or not.
            return {"name": place.volume, "type": "directory", "size": 0}
        try:
            return self._entry(place, place.files.info(place.s3_path))
        except FileNotFoundError:
            raise FileNotFoundError(f"volume://{place.volume}/{place.key}") from None

    def _open(
        self,
        path: str,
        mode: str = "rb",
        block_size: int | None = None,
        autocommit: bool = True,
        cache_options: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> Any:
        place = self._place(path)
        if not place.key:
            raise IsADirectoryError(f"volume://{place.volume} is a volume, not a file")
        return place.files._open(
            place.s3_path,
            mode,
            block_size=block_size,
            autocommit=autocommit,
            cache_options=cache_options,
            **kwargs,
        )

    def rm_file(self, path: str) -> None:
        place = self._place(path)
        if not place.key:
            raise PermissionError(f"volume://{place.volume} is a volume: delete it in the console")
        place.files.rm_file(place.s3_path)

    def _rm(self, path: str) -> None:
        self.rm_file(path)

    def cp_file(self, path1: str, path2: str, **kwargs: Any) -> None:
        # Through the run, as the signer signs no copy between keys.
        with self.open(path1, "rb") as read, self.open(path2, "wb") as write:
            shutil.copyfileobj(read, write, CHUNK)

    def mkdir(self, path: str, create_parents: bool = True, **kwargs: Any) -> None:
        """Nothing to do: a folder is there once a file is in it."""
        self._place(path)

    def makedirs(self, path: str, exist_ok: bool = False) -> None:
        self._place(path)

    def rmdir(self, path: str) -> None:
        """Nothing to do: a folder is gone once its files are."""

    def modified(self, path: str) -> Any:
        return self.info(path)["LastModified"]

    def _entry(self, place: Place, entry: dict[str, Any]) -> dict[str, Any]:
        return {**entry, "name": place.logical(entry["name"])}

    def _place(self, path: str) -> Place:
        parts = self._strip_protocol(path).split("/", 3)
        if len(parts) < 3 or not all(parts[:3]):
            raise ValueError(
                f"volume://{'/'.join(parts)} names no volume: write "
                "volume://<catalog>/<namespace>/<volume>/<path>"
            )
        catalog, namespace, name = parts[:3]
        token = self.tokens.token(catalog)
        location = self._location(catalog, namespace, name, token)
        return Place(
            files=self._client(catalog, location, token),
            location=location,
            volume=f"{catalog}/{namespace}/{name}",
            key=parts[3] if len(parts) == 4 else "",
        )

    def _location(self, catalog: str, namespace: str, name: str, token: CurrentToken) -> Location:
        volume = f"{catalog}/{namespace}/{name}"
        with self._lock:
            if volume in self._locations:
                return self._locations[volume]
        where = "/".join(quote(part, safe="") for part in (catalog, namespace, name))
        response = requests.get(
            f"{self.signer_uri}/v1/volumes/{where}",
            headers={"Authorization": f"Bearer {token.value}"},
            timeout=TIMEOUT_SECONDS,
        )
        if response.status_code == 404:
            raise FileNotFoundError(f"volume://{volume}: no such volume")
        if response.status_code != 200:
            raise PermissionError(f"volume://{volume}: {_signer_error(response)}")
        found = response.json()
        location = Location(
            bucket=found["bucket"],
            prefix=found["prefix"],
            endpoint=found["endpoint"],
            region=found["region"],
        )
        with self._lock:
            self._locations[volume] = location
        return location

    def _client(self, catalog: str, location: Location, token: CurrentToken) -> S3FileSystem:
        key = (catalog, location.endpoint, location.region)
        with self._lock:
            if key not in self._clients:
                self._clients[key] = signed_file_system(location, self.signer_uri, token)
            return self._clients[key]


def signed_file_system(location: Location, signer_uri: str, token: CurrentToken) -> S3FileSystem:
    """An S3 client whose every request the volume signer signs."""
    files = S3FileSystem(
        client_kwargs={"endpoint_url": location.endpoint, "region_name": location.region},
        # The signer signs path-style requests only.
        config_kwargs={"signature_version": UNSIGNED, "s3": {"addressing_style": "path"}},
        use_listings_cache=False,
        skip_instance_cache=True,
    )
    signer = RemoteSigner(signer_uri, token)
    files.s3.meta.events.register_last("before-sign.s3", signer, unique_id="volume-signer")
    return files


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


class SignRefused(PermissionError):
    """The volume signer would not sign a request."""


def _signer_error(response: requests.Response) -> str:
    try:
        message = response.json()["error"]["message"]
    except ValueError, KeyError, TypeError:
        message = response.reason
    return f"the volume signer refused (HTTP {response.status_code}): {message}"
