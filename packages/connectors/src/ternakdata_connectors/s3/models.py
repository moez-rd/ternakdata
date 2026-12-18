import re
from pathlib import PurePosixPath
from typing import Annotated, ClassVar, Literal, Self
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from ternakdata_connectors.base import Settings, Source
from ternakdata_connectors.types import Identifier, unique

# S3's rules for bucket names: 3 to 63 lowercase letters, digits, dots and dashes.
BUCKET = r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$"
HttpUrl = Annotated[str, Field(pattern=r"^https?://[^\s/?#]+/?$", max_length=500)]
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def _folder(path: str) -> str:
    """A folder in the bucket: "" for all of it, else parts without `.`, `..`, empty
    ones, backslashes or control characters. Kept without a trailing slash."""
    folder = path.strip("/")
    if not folder:
        return ""
    if "\\" in folder or CONTROL.search(folder):
        raise ValueError("a folder holds no backslash or control character")
    if any(part in ("", ".", "..") for part in folder.split("/")):
        raise ValueError("a folder has no empty, '.' or '..' part")
    return folder


def _glob(pattern: str) -> str:
    if pattern.startswith("/") or "\\" in pattern or CONTROL.search(pattern):
        raise ValueError("a glob is relative to the prefix, with '/' between folders")
    if any(part in (".", "..") for part in pattern.split("/")):
        raise ValueError("a glob has no '.' or '..' part")
    return pattern


Folder = Annotated[str, Field(max_length=900), AfterValidator(_folder)]
Glob = Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_glob)]


class S3Settings(Settings):
    endpoint_url: HttpUrl | None = Field(
        default=None,
        description="An S3-compatible service, such as https://minio.example.com. None: AWS S3",
    )
    region: Annotated[str, Field(pattern=r"^[a-z0-9-]{1,30}$")] = "us-east-1"
    bucket: Annotated[str, Field(pattern=BUCKET)]
    access_key_id: Annotated[str, Field(min_length=1, max_length=128)]
    addressing: Literal["path", "virtual"] = Field(
        default="path",
        description="path: https://host/bucket/key, which most S3-compatible services need. "
        "virtual: https://bucket.host/key",
    )

    def address(self) -> str:
        return f"{self.endpoint().rstrip('/')}/{self.bucket}"

    def endpoint(self) -> str:
        """The service's URL: the endpoint, or AWS S3's in the region."""
        return self.endpoint_url or f"https://s3.{self.region}.amazonaws.com"

    def keeps_secret(self, old: Self) -> bool:
        # The same key, sent to the same service: another bucket there is fine.
        return self.access_key_id == old.access_key_id and _service(self) == _service(old)


def _service(settings: S3Settings) -> str:
    if settings.endpoint_url is None:
        return "aws"
    parts = urlsplit(settings.endpoint_url)
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}"


class S3Files(BaseModel):
    """Files of the bucket, copied into a folder of its name in the ingestion's volume,
    with their paths below `prefix`."""

    model_config = ConfigDict(extra="forbid")

    name: Identifier = Field(description="The folder they are copied into")
    prefix: Folder = Field(default="", description="The folder in the bucket. Empty: all of it")
    glob: Glob = Field(
        default="**",
        description="Which files below the prefix: * within one folder, ** across folders, "
        "such as **/*.pdf",
    )
    mode: Literal["append", "replace"] = Field(
        description="append: copy new and changed files. replace: also delete the copies of "
        "files gone from the bucket"
    )

    def matches(self, relative_path: str) -> bool:
        """Whether the file at `relative_path` (below the prefix) is one of these files."""
        return PurePosixPath(relative_path).full_match(self.glob)

    @property
    def key_prefix(self) -> str:
        """The prefix as keys start with it: the folder and a slash, or ""."""
        return f"{self.prefix}/" if self.prefix else ""


class S3Source(Source):
    items_field: ClassVar[str] = "files"

    files: Annotated[list[S3Files], Field(min_length=1, max_length=20)]

    @model_validator(mode="after")
    def _check(self) -> Self:
        unique(self.table_names, "set of files")
        return self
