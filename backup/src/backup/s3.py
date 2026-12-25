"""S3 storage as the backup destination: a bucket, or a folder in it.

restic does the storing. Before it, a few requests of our own find out what is wrong with the
settings: restic sends a refused request again for minutes, makes a bucket that is missing, and
does not say what else a folder holds."""

import re
from urllib.parse import quote, urlsplit

import botocore.session
from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    EndpointConnectionError,
    ReadTimeoutError,
    SSLError,
)

from backup.destination import Destination
from backup.restic import Restic
from backup.settings import DOCS, BackupError, S3Settings

DEFAULT_REGION = "us-east-1"

# Seconds to wait for a connection, and for an answer. Each request is tried twice.
TIMEOUT = 10

# Answers to the question for a bucket's region that do not end the search for it: the key may
# not ask, the storage does not know the question, or it names the region that it expects.
REGION_UNKNOWN = {
    "AccessDenied",
    "AuthorizationHeaderMalformed",
    "InvalidRegion",
    "NotImplemented",
}


class S3(Destination):
    new_start = "BACKUP_S3_FOLDER to another, empty folder of the bucket"
    if_emptied = (
        "Someone, or a lifecycle rule of the bucket, removed them. A bucket with versioning can "
        "bring them back."
    )

    def __init__(self, settings: S3Settings) -> None:
        """Refuses settings that cannot be right, without asking the storage."""
        s3 = settings
        missing = [
            name
            for name, value in {
                "BACKUP_S3_ENDPOINT": s3.endpoint,
                "BACKUP_S3_BUCKET": s3.bucket,
                "BACKUP_S3_ACCESS_KEY": s3.access_key,
                "BACKUP_S3_SECRET_KEY": s3.secret_key,
            }.items()
            if not value
        ]
        if missing:
            raise BackupError(
                f"S3 storage as the backup destination needs {_and(missing)} in .env."
            )
        try:
            url = urlsplit(s3.endpoint)
            right = url.scheme in ("http", "https") and url.hostname and url.port != 0
        except ValueError:
            right = False
        # Not repeated in the message: a key may be in it.
        if not right or "@" in s3.endpoint or url.path.strip("/") or url.query or url.fragment:
            raise BackupError(
                "BACKUP_S3_ENDPOINT in .env must be the address of the S3 storage and no more, "
                "such as https://s3.eu-central-1.amazonaws.com: with https:// or http://, "
                "without the bucket, a folder or a key."
            )
        if not re.fullmatch(r"[\w.-]+", s3.bucket, re.ASCII) or not s3.bucket.strip("."):
            raise BackupError(
                "BACKUP_S3_BUCKET in .env must be the name of a bucket. A folder in it goes in "
                "BACKUP_S3_FOLDER."
            )
        folder = s3.folder.strip("/")
        if folder and not all(part.strip(".") for part in folder.split("/")):
            raise BackupError(
                "BACKUP_S3_FOLDER in .env must be a folder of the bucket, such as "
                "backups/ternakdata."
            )

        self._settings = settings
        self._endpoint = s3.endpoint.rstrip("/")
        self._folder = folder
        # The place of the repository, in the storage.
        self._path = "/".join(filter(None, [s3.bucket, folder]))
        self.name = f"{self._endpoint}/{self._path}"

    def place(self) -> dict[str, str]:
        return {
            "kind": "s3",
            "endpoint": self._endpoint,
            "bucket": self._settings.bucket,
            "folder": self._folder,
        }

    def look(self) -> tuple[Restic, bool]:
        try:
            region = self._region()
            empty = self._is_empty(region)
        except (BotoCoreError, ClientError) as error:
            raise BackupError(self._explain(error)) from error
        return Restic(f"s3:{self._endpoint}/{quote(self._path)}", region=region), empty

    def check_writable(self) -> None:
        """Left to restic's first request, which is one to write: a file of our own could be one
        that nobody can remove again, in a bucket with object lock."""

    def check_removable(self) -> None:
        """Asks to remove a lock that is not there, which only a key without the right is
        refused. restic cannot tell: its own locks stay then, and are all that it sees."""
        try:
            self._client(self._region()).delete_object(
                Bucket=self._settings.bucket, Key=f"{self._prefix()}locks/none"
            )
        except (BotoCoreError, ClientError) as error:
            if isinstance(error, ClientError) and _code(error) == "AccessDenied":
                raise BackupError(
                    f"The key may not delete files. Give it the right s3:DeleteObject, as in {DOCS}"
                ) from error
            raise BackupError(self._explain(error)) from error

    def _region(self) -> str:
        """The bucket's region, which each request must be signed for. Found as restic does."""
        try:
            answer = self._client(DEFAULT_REGION).get_bucket_location(Bucket=self._settings.bucket)
        except ClientError as error:
            if _code(error) not in REGION_UNKNOWN:
                raise
            return error.response["Error"].get("Region") or DEFAULT_REGION
        region = answer.get("LocationConstraint") or DEFAULT_REGION
        # The oldest buckets of Amazon.
        return "eu-west-1" if region == "EU" else region

    def _is_empty(self, region: str) -> bool:
        prefix = self._prefix()
        listed = self._client(region).list_objects_v2(
            Bucket=self._settings.bucket, Prefix=prefix, MaxKeys=2
        )
        # Storage consoles make a folder as an object with the folder's name.
        return all(entry["Key"] == prefix for entry in listed.get("Contents", []))

    def _prefix(self) -> str:
        return f"{self._folder}/" if self._folder else ""

    def _client(self, region: str):
        client = botocore.session.Session().create_client(
            "s3",
            region_name=region,
            endpoint_url=self._endpoint,
            aws_access_key_id=self._settings.access_key,
            aws_secret_access_key=self._settings.secret_key,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=TIMEOUT,
                read_timeout=TIMEOUT,
                retries={"total_max_attempts": 2},
            ),
        )
        client.meta.events.register("before-call.s3", _stay_in_region)
        return client

    def _explain(self, error: BotoCoreError | ClientError) -> str:
        endpoint = self._endpoint
        if isinstance(error, ClientError):
            return self._explain_answer(error)
        if isinstance(error, SSLError):
            return (
                f"{endpoint} has no secure connection that can be trusted: {_reason(error)}. "
                "Check BACKUP_S3_ENDPOINT in .env. Its certificate must come from a public "
                "authority; storage without one needs http://."
            )
        if isinstance(error, EndpointConnectionError | ConnectTimeoutError | ReadTimeoutError):
            return (
                f"{endpoint} cannot be reached: {_reason(error)}. Check BACKUP_S3_ENDPOINT in "
                ".env, and this machine's network."
            )
        return self._no_s3(_reason(error))

    def _no_s3(self, reason: str) -> str:
        return (
            f"{self._endpoint} does not answer as S3 storage does: {reason.rstrip('.')}. Check "
            "BACKUP_S3_ENDPOINT in .env."
        )

    def _explain_answer(self, error: ClientError) -> str:
        endpoint, bucket = self._endpoint, self._settings.bucket
        code = _code(error)
        said = error.response["Error"].get("Message", "")
        if not code or code.isdigit():
            return self._no_s3(f"HTTP {error.response['ResponseMetadata']['HTTPStatusCode']}")
        match code:
            case "NoSuchBucket":
                return (
                    f"{endpoint} has no bucket {bucket}. Make it there, or correct "
                    "BACKUP_S3_BUCKET in .env."
                )
            case "InvalidAccessKeyId":
                return f"{endpoint} does not know the key. Check BACKUP_S3_ACCESS_KEY in .env."
            case "SignatureDoesNotMatch":
                return (
                    f"{endpoint} refuses the key: its secret is wrong. Check "
                    "BACKUP_S3_SECRET_KEY in .env."
                )
            case "AccessDenied":
                return (
                    f"The key may not use the bucket {bucket} at {endpoint}, or there is none. "
                    f"Check BACKUP_S3_BUCKET in .env, or give the key the rights in {DOCS}."
                )
        return f"{endpoint} refuses the bucket {bucket}: {said} ({code})"


def _stay_in_region(params: dict, **_: object) -> None:
    """Keeps the client from answering a wrong region by itself with the right one, which restic
    has to know too: tells it that it did so already."""
    params["context"]["s3_redirect"]["redirected"] = True


def _code(error: ClientError) -> str:
    return error.response["Error"].get("Code", "")


def _reason(error: BaseException) -> str:
    """What the system said, such as "Connection refused", from under the client's own words."""
    if isinstance(error, ConnectTimeoutError | ReadTimeoutError):
        return "it does not answer"
    reason = str(error)
    cause: BaseException | None = getattr(error, "kwargs", {}).get("error")
    while cause is not None:
        if isinstance(cause, OSError):
            reason = cause.strerror or str(cause)
        cause = cause.__cause__ or cause.__context__
    return reason


def _and(names: list[str]) -> str:
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))
