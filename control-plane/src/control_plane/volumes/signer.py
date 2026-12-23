"""The volume signer: signs the S3 requests of runs and Spark for the files of volumes.

Runs and Spark hold no storage credential. A run, or a Spark session, asks here with a
catalog token (a run's or a query session's) for the headers of one S3 request, then
sends it to RustFS itself: bytes never pass through the control plane. The request and
answer follow Iceberg's S3 remote signer (`POST v1/aws/s3/sign`), as Lakekeeper does for
tables. Spark's volume file system first asks where a volume's files are (`locate`).

What is signed, RustFS enforces: it refuses `x-amz-*` headers that were not signed, a
query changed after signing, and a body that does not match `x-amz-content-sha256`. So
checking the method, the URL and the headers here decides what the request can do.

A token names its project, whose it is and its access (issuer/subjects.py). A request is
signed only when everything it reaches lies in volumes (`volumes/<id>/…`) of one active
catalog's bucket that the grants let its holder read, and write if it writes, its path passes
volumes/paths.py, and a token that may only read asks only to read. Bucket-level operations are
refused, except a list whose prefix lies in a volume and a DeleteObjects whose every key does.
"""

import hashlib
import logging
import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

from botocore.auth import S3SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.grants.access import reachable_by, volume_reachable_by
from control_plane.issuer.service import Issuer
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.paths import InvalidPathError
from control_plane.runs.tokens import verify_catalog_token
from control_plane.volumes.models import Volume
from control_plane.volumes.paths import VOLUMES_PREFIX, check_file, check_folder, volume_prefix

logger = logging.getLogger(__name__)

READS = frozenset({"GET", "HEAD"})
WRITES = frozenset({"PUT", "POST", "DELETE"})
# AWS SDKs name the operation in the query; S3 ignores it.
ANY_QUERY = frozenset({"x-id"})
RESPONSE_OVERRIDES = frozenset(
    {
        "response-cache-control",
        "response-content-disposition",
        "response-content-encoding",
        "response-content-language",
        "response-content-type",
        "response-expires",
    }
)
# The query parameters an object request may carry, by method: reads, writes, multipart.
# Anything else (acl, tagging, retention, legal-hold, restore, select…) is refused.
OBJECT_QUERIES: Mapping[str, frozenset[str]] = {
    "GET": frozenset({"versionId", "partNumber", "uploadId", "max-parts", "part-number-marker"})
    | RESPONSE_OVERRIDES,
    "HEAD": frozenset({"versionId", "partNumber"}) | RESPONSE_OVERRIDES,
    "PUT": frozenset({"partNumber", "uploadId"}),
    # Starting (`uploads`) or completing (`uploadId`) a multipart upload, nothing else.
    "POST": frozenset({"uploads", "uploadId"}),
    "DELETE": frozenset({"versionId", "uploadId"}),
}
# ListObjects (v1 and v2), which must have a prefix in a volume.
LIST_QUERIES = frozenset(
    {
        "list-type",
        "prefix",
        "delimiter",
        "max-keys",
        "continuation-token",
        "start-after",
        "encoding-type",
        "fetch-owner",
        "marker",
    }
)
# Headers that would give an object rights or locks of its own, or another identity.
REFUSED_HEADERS = (
    "x-amz-acl",
    "x-amz-grant-",
    "x-amz-object-lock-",
    "x-amz-bypass-governance-retention",
    "x-amz-security-token",
)
# Signed here, from the URL and the time: whatever the client sent is dropped.
DROPPED_HEADERS = frozenset({"authorization", "host", "x-amz-date"})
PAYLOAD_HEADER = "x-amz-content-sha256"
UNSIGNED_PAYLOAD = "UNSIGNED-PAYLOAD"
# Hashes the client can give without the secret: none, or the body's SHA-256. Chunk
# signatures (STREAMING-AWS4-HMAC-SHA256-…) need the secret, so they cannot be asked for.
UNSIGNED_PAYLOADS = frozenset({UNSIGNED_PAYLOAD, "STREAMING-UNSIGNED-PAYLOAD-TRAILER"})
SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")
COPY_SOURCE = "x-amz-copy-source"
# DeleteObjects takes at most this many keys.
MAX_DELETE_KEYS = 1000


class SignRefused(Exception):
    """The request is not signed. The message is safe to show to the run."""


class SignInvalid(SignRefused):
    """The request to sign is malformed."""


class VolumeUnknown(Exception):
    """The catalog has no volume with the name asked for."""


@dataclass(frozen=True)
class VolumeLocation:
    """Where a volume's files are, as runs and Spark reach the object storage."""

    bucket: str
    # `volumes/<id>/`
    prefix: str
    endpoint: str
    region: str


@dataclass(frozen=True)
class S3Request:
    """An S3 request to sign, as Iceberg's S3SignRequest gives it."""

    method: str
    uri: str
    # Headers may use any case; normalized internally.
    headers: Mapping[str, Sequence[str]]
    # The body, sent only for DeleteObjects, whose keys are in it.
    body: str | None = None


@dataclass(frozen=True)
class _Reach:
    """What a request reaches: the bucket, the volumes its keys and prefixes lie in, and
    whether it writes."""

    bucket: str
    volumes: frozenset[uuid.UUID]
    write: bool


def _reach_of(request: S3Request, endpoint: str) -> _Reach:
    """What `request` reaches, if it is one the signer may sign. Raises SignRefused."""
    method = request.method.upper()
    if method not in READS | WRITES:
        raise SignInvalid(f"Unsupported method {request.method}")
    parts = urlsplit(request.uri)
    if _origin(request.uri) != _origin(endpoint) or "@" in parts.netloc or parts.fragment:
        raise SignRefused("Only requests to the object storage, path-style, are signed")
    for name in request.headers:
        if name.startswith(REFUSED_HEADERS):
            raise SignRefused(f"Requests with {name} are not signed")
    bucket, _, raw_key = parts.path.removeprefix("/").partition("/")
    if not bucket or "%" in bucket:
        raise SignInvalid("The URI names no bucket")
    query = _query(parts.query)
    names = set(query) - ANY_QUERY
    write = method in WRITES

    if raw_key:
        allowed = OBJECT_QUERIES[method]
        if names - allowed:
            raise SignRefused(
                f"Unsupported {method} on an object: {', '.join(sorted(names - allowed))}"
            )
        if method == "POST" and len(names) != 1:
            raise SignRefused("POST on an object only starts or completes a multipart upload")
        volumes = {_volume_of(unquote(raw_key))}
        copy = _single(request.headers, COPY_SOURCE)
        if copy is not None:
            if method != "PUT":
                raise SignRefused(f"{COPY_SOURCE} goes with PUT only")
            source_bucket, source_key = _copy_source(copy)
            if source_bucket != bucket:
                raise SignRefused("A copy reads from the same catalog only")
            volumes.add(_volume_of(source_key))
        _check_payload(request, delete_body=None)
        return _Reach(bucket, frozenset(volumes), write)

    if method == "GET" and names <= LIST_QUERIES and "prefix" in names:
        if query.get("list-type", "2") != "2":
            raise SignInvalid("list-type is 2, or left out")
        _check_payload(request, delete_body=None)
        return _Reach(bucket, frozenset({_volume_of(query["prefix"], prefix=True)}), write=False)
    if method == "POST" and names == {"delete"}:
        if request.body is None:
            raise SignInvalid("DeleteObjects needs its body, which names the keys")
        _check_payload(request, delete_body=request.body)
        keys = _delete_keys(request.body)
        return _Reach(bucket, frozenset(_volume_of(key) for key in keys), write=True)
    raise SignRefused("Bucket-level operations are not signed, except a list with a prefix")


async def _check_reach(session: AsyncSession, reach: _Reach, subject: ProjectSubject) -> None:
    """Refuses `reach` unless a token of `subject` may have it."""
    if reach.write and subject.access != Access.WRITE:
        raise SignRefused("The token may only read")
    rows = await session.execute(
        select(Volume.id, volume_reachable_by(subject, Access.WRITE))
        .join(Catalog, Catalog.id == Volume.catalog_id)
        .where(
            Volume.id.in_(reach.volumes),
            Catalog.bucket == reach.bucket,
            Catalog.status == CatalogStatus.ACTIVE,
            volume_reachable_by(subject, Access.READ),
        )
    )
    writable = {volume_id: may_write for volume_id, may_write in rows}
    if missing := reach.volumes - writable.keys():
        raise SignRefused(f"The token reaches no volume {min(missing)} in this bucket")
    if reach.write and not all(writable.values()):
        raise SignRefused("The token may only read this volume")


class _ClientPayloadHash(S3SigV4Auth):
    """S3's SigV4 (paths as they are), with the client's own `x-amz-content-sha256`: the
    signer never has the body, so S3SigV4Auth's own hash of it would be wrong."""

    def payload(self, request: AWSRequest) -> str:
        return request.context[PAYLOAD_HEADER]


class VolumeSigner:
    """Signs requests to the object storage at `endpoint`, as runs reach it, with the
    control plane's key, only after verifying the token and what the request reaches."""

    def __init__(
        self, endpoint: str, region: str, access_key: str, secret_key: str, issuer: Issuer
    ) -> None:
        self._endpoint = endpoint
        self._region = region
        self._issuer = issuer
        self._auth = _ClientPayloadHash(Credentials(access_key, secret_key), "s3", region)

    async def sign(
        self, session: AsyncSession, token: str, request: S3Request
    ) -> dict[str, list[str]]:
        """Verifies `token`, checks `request` against its catalogs and access, and returns
        the headers to send `request` with. Raises TokenRefused, SignInvalid or
        SignRefused."""
        verified = await verify_catalog_token(session, self._issuer, token)
        try:
            normalized = S3Request(
                method=request.method,
                uri=request.uri,
                headers=_lowercase_headers(request.headers),
                body=request.body,
            )
            reach = _reach_of(normalized, self._endpoint)
            await _check_reach(session, reach, verified.subject)
        except SignRefused as exc:
            logger.info("%s: %s %s not signed: %s", verified, request.method, request.uri, exc)
            raise
        return self._sign(normalized)

    async def locate(
        self, session: AsyncSession, token: str, catalog: str, namespace: str, volume: str
    ) -> VolumeLocation:
        """Where the files of `catalog.namespace.volume` are, for a token that reaches it.
        Raises TokenRefused, SignRefused (it does not) or VolumeUnknown (it reaches all of the
        namespace, which has no such volume)."""
        verified = await verify_catalog_token(session, self._issuer, token)
        row = (
            await session.execute(
                select(Volume.id, Catalog.bucket)
                .join(Catalog, Catalog.id == Volume.catalog_id)
                .where(
                    Catalog.sql_name == catalog,
                    Catalog.status == CatalogStatus.ACTIVE,
                    Volume.namespace == namespace,
                    Volume.name == volume,
                    volume_reachable_by(verified.subject, Access.READ),
                )
            )
        ).one_or_none()
        if row is None:
            reached = select(Catalog.id).where(
                Catalog.sql_name == catalog,
                Catalog.status == CatalogStatus.ACTIVE,
                reachable_by(verified.subject, Access.READ, namespace),
            )
            if await session.scalar(reached) is None:
                raise SignRefused(f"The token reaches no volume '{catalog}.{namespace}.{volume}'")
            raise VolumeUnknown(f"Catalog '{catalog}' has no volume {namespace}.{volume}")
        return VolumeLocation(row.bucket, volume_prefix(row.id), self._endpoint, self._region)

    def _sign(self, request: S3Request) -> dict[str, list[str]]:
        """The headers to send `request` with: the client's, with the signature's."""
        headers = {
            name: ",".join(values)
            for name, values in request.headers.items()
            if name not in DROPPED_HEADERS
        }
        signing = AWSRequest(method=request.method.upper(), url=request.uri, headers=headers)
        signing.context[PAYLOAD_HEADER] = headers.get(PAYLOAD_HEADER, UNSIGNED_PAYLOAD)
        self._auth.add_auth(signing)
        return {name: [value] for name, value in signing.headers.items()}


def _lowercase_headers(headers: Mapping[str, Sequence[str]]) -> dict[str, list[str]]:
    """Headers by lowercase name. A name given twice, in any case, is refused."""
    lowered: dict[str, list[str]] = {}
    for name, values in headers.items():
        key = name.strip().lower()
        if key in lowered:
            raise SignInvalid(f"Header {key} is given twice")
        lowered[key] = list(values)
    return lowered


def _origin(url: str) -> tuple[str, str, int | None]:
    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        raise SignInvalid("The URI has an invalid port") from None
    scheme = parts.scheme.lower()
    return scheme, (parts.hostname or "").lower(), port or {"http": 80, "https": 443}.get(scheme)


def _query(text: str) -> dict[str, str]:
    """The query's parameters, decoded as S3 decodes them. Repeats are refused."""
    query: dict[str, str] = {}
    for pair in text.split("&") if text else []:
        name, _, value = pair.partition("=")
        name = unquote(name)
        if name in query:
            raise SignInvalid(f"Query parameter {name} is given twice")
        query[name] = unquote(value)
    return query


def _single(headers: Mapping[str, Sequence[str]], name: str) -> str | None:
    values = headers.get(name)
    if values is None:
        return None
    if len(values) != 1:
        raise SignInvalid(f"Header {name} has more than one value")
    return values[0]


def _volume_of(key: str, *, prefix: bool = False) -> uuid.UUID:
    """The volume that `key` lies in: `volumes/<id>/` and a path that volumes/paths.py
    accepts. A list's `prefix` may end anywhere past `volumes/<id>/`."""
    rest = key.removeprefix(VOLUMES_PREFIX)
    volume, slash, path = rest.partition("/")
    try:
        volume_id = uuid.UUID(volume)
    except ValueError:
        volume_id = None
    if rest == key or not slash or volume_id is None or str(volume_id) != volume:
        what = "list's prefix" if prefix else "key"
        raise SignRefused(f"The {what} is not in a volume: volumes/<volume id>/…")
    try:
        if path.endswith("/"):
            check_folder(path)
        elif path:
            check_file(path)
    except InvalidPathError as exc:
        raise SignRefused(str(exc)) from None
    return volume_id


def _copy_source(value: str) -> tuple[str, str]:
    """The bucket and key of `x-amz-copy-source`: `[/]bucket/key[?versionId=…]`, the key
    URL-encoded."""
    source, _, version = value.partition("?")
    if version and not version.startswith("versionId="):
        raise SignInvalid(f"{COPY_SOURCE} takes only a versionId")
    bucket, _, key = unquote(source).removeprefix("/").partition("/")
    if not bucket or not key:
        raise SignInvalid(f"{COPY_SOURCE} names no bucket and key")
    return bucket, key


def _check_payload(request: S3Request, delete_body: str | None) -> None:
    """The body's hash must be one the client can give. For DeleteObjects it must be
    the hash of the body checked here, so RustFS refuses any other body."""
    claimed = _single(request.headers, PAYLOAD_HEADER)
    if delete_body is not None:
        if claimed != hashlib.sha256(delete_body.encode()).hexdigest():
            raise SignRefused(f"DeleteObjects needs the SHA-256 of its body in {PAYLOAD_HEADER}")
    elif claimed is not None and claimed not in UNSIGNED_PAYLOADS and not SHA256_HEX.match(claimed):
        raise SignInvalid(f"{PAYLOAD_HEADER} is {UNSIGNED_PAYLOAD} or the body's SHA-256")


def _delete_keys(body: str) -> list[str]:
    """The keys a DeleteObjects body names. Only plain XML is read: no DTD, entity,
    comment, CDATA or processing instruction past the declaration."""
    content = body.lstrip()
    if content.startswith("<?xml"):
        content = content.partition("?>")[2]
    if "<!" in content or "<?" in content:
        raise SignInvalid("The DeleteObjects body is plain XML only")
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError:
        raise SignInvalid("The DeleteObjects body is not valid XML") from None
    keys = _texts(root.iter(), "Key")
    if not keys:
        raise SignInvalid("The DeleteObjects body names no key")
    if len(keys) > MAX_DELETE_KEYS:
        raise SignInvalid(f"DeleteObjects takes at most {MAX_DELETE_KEYS} keys")
    return keys


def _texts(elements: Iterable[ElementTree.Element], name: str) -> list[str]:
    """The text of every element called `name`, in any namespace, which must hold text only."""
    texts = []
    for element in elements:
        if element.tag.rpartition("}")[2] != name:
            continue
        if len(element):
            raise SignInvalid(f"A {name} holds text only")
        texts.append(element.text or "")
    return texts
