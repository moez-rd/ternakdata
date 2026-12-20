"""What a run is given (RunSpec, on stdin) and what it answers (RunResult, on stdout).

The contract with the orchestrator, which starts one runner process per run with the
spec the control plane made.
Everything a run needs is in the spec, secrets included: the runner reads no
configuration of its own, and keeps nothing between runs.
"""

from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    TypeAdapter,
    model_validator,
)

from ternakdata_connectors import python, volume
from ternakdata_connectors.base import Reads, Settings, Source
from ternakdata_connectors.registry import READERS, connector, variants
from ternakdata_connectors.types import CONTROL, Identifier


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CatalogAuth(Strict):
    """A run token for the catalog server: short-lived, so the runner renews it while the
    run lasts (dlt_runner.tokens)."""

    token: SecretStr
    # The control plane's token exchange (RFC 8693): trades a valid run token for a new one.
    exchange_url: str


class Storage(Strict):
    """Direct access to the object storage, for dlt's own files (its state and load
    records). Table data goes through the catalog server instead (remote signing). The keys
    are temporary and reach only <bucket>/<namespace>/."""

    endpoint: str
    region: str = "us-east-1"
    access_key: str
    secret_key: SecretStr
    session_token: SecretStr


class TableTarget(Strict):
    """Tables of a namespace of an Iceberg catalog, on the Iceberg REST catalog server
    (Lakekeeper): each item of the source into the table of its name."""

    kind: Literal["tables"]
    catalog_uri: str
    # Lakekeeper names a warehouse by its project: "<project id>/<catalog slug>".
    warehouse: str
    namespace: Identifier
    # The catalog's bucket. dlt keeps its own state files there too, beside the tables.
    bucket: str
    auth: CatalogAuth
    storage: Storage


class VolumeFolder(Strict):
    """A folder of a volume, reached with no storage key: the control plane's volume signer
    signs each request, for the run token's catalog and only within its volumes."""

    # The object storage, which the run reaches directly.
    endpoint: str
    region: str = "us-east-1"
    bucket: str
    # Where the keys of its files start: volumes/<volume id>/<folder>, ending in "/".
    prefix: str
    # The folder as people name it, volume://catalog/namespace/volume/folder, ending in "/".
    path: str
    # Iceberg's S3 remote signer: POST <signer_uri>/v1/aws/s3/sign.
    signer_uri: str
    auth: CatalogAuth


class VolumeTarget(VolumeFolder):
    """A folder of a volume, written with a writer token: each item's files into a folder
    of its name below it."""

    kind: Literal["volume"]


class NoSettings(Settings):
    """A volume source's: it reads no connection."""

    def address(self) -> str:
        return ""

    def needs_secret(self) -> bool:
        return False


Target = Annotated[TableTarget | VolumeTarget, Field(discriminator="kind")]


class RunSpec(Strict):
    # Names the dlt pipeline. Its state (the cursors) is kept in the target under this
    # name, so it must stay the same for every run of one ingestion.
    ingestion: Identifier
    # The connector, from ternakdata_connectors.registry, "volume" for files of a volume, or
    # "python" for code. Says what settings and source are.
    kind: str
    # The connection's settings and secret. A volume source has neither.
    settings: Settings
    secret: SecretStr | None = None
    # What to read: tables, resources, sets of files... Each becomes a table, or for a
    # connector that reads files, a folder of the target volume.
    source: Source
    # For a volume source: the volume, its whole folder, read with a reader token.
    source_volume: VolumeFolder | None = None
    # Whether requests may go to private addresses (loopback, private networks).
    allow_private: bool = False
    # Copy only these of the source's tables. None: all of them.
    select: list[str] | None = None
    target: Target
    # Start the selected tables over: empty them, forget their cursors, and copy every row
    # again. The others keep theirs. For files: copy every file again, up to date or not.
    full_refresh: bool = False

    @model_validator(mode="after")
    def _check_select(self) -> Self:
        if self.settings.needs_secret() and self.secret is None:
            raise ValueError("these settings need a secret")
        if (self.kind == volume.KIND) != (self.source_volume is not None):
            raise ValueError("a source_volume is for a volume source, and only for it")
        files = reads(self.kind) == "files"
        if files != isinstance(self.target, VolumeTarget):
            raise ValueError(f"{self.kind} writes {'files to a volume' if files else 'tables'}")
        if self.select is not None and self.kind == python.KIND:
            raise ValueError("python loads every resource its code gives: no select")
        if self.select is not None:
            unknown = sorted(set(self.select) - set(self.source.table_names))
            if unknown or not self.select:
                raise ValueError(f"select names what the source does not have: {unknown}")
        return self

    @property
    def names(self) -> list[str]:
        """The tables (or folders of files) this run writes, as the source names them."""
        return self.select if self.select is not None else self.source.table_names


def reads(kind: str) -> Reads:
    """What a source of `kind` reads: a volume source reads rows of its files, and Python
    code gives rows."""
    return "rows" if kind in (volume.KIND, python.KIND) else connector(kind).reads


class VolumeRunSpec(RunSpec):
    kind: Literal["volume"]
    settings: NoSettings = NoSettings()
    source: volume.VolumeSource


def _code_path(path: str) -> str:
    parts = path.split("/")
    if "\\" in path or CONTROL.search(path) or any(part in ("", ".", "..") for part in parts):
        raise ValueError("a path of the code is relative, with no '.', '..' or empty part")
    return path


class PythonCode(Strict):
    """A published version of the code: its folder's files, by path relative to it."""

    version: int
    files: dict[Annotated[str, Field(max_length=1024), AfterValidator(_code_path)], str]


class CodeConnection(Strict):
    """The connection a Python ingestion's code gets, of any kind: its settings as the code
    gets them (a custom connection's values by name). Its secret is the spec's."""

    kind: str
    settings: dict[str, Any]


class PythonRunSpec(RunSpec):
    kind: Literal["python"]
    settings: NoSettings = NoSettings()
    source: python.PythonSource
    code: PythonCode
    connection: CodeConnection | None = None

    @model_validator(mode="after")
    def _check_main(self) -> Self:
        if self.source.main not in self.code.files:
            raise ValueError("the code has no main file")
        if not isinstance(self.target, TableTarget):
            raise ValueError("python writes tables")
        return self


# A RunSpec of one connector that reads: PostgresRunSpec, RestApiRunSpec, ... told apart by
# kind; VolumeRunSpec and PythonRunSpec.
_RUN_SPEC: TypeAdapter[Any] = TypeAdapter(
    variants(
        lambda connector: RunSpec,
        "RunSpec",
        lambda connector: {
            "settings": (connector.settings, ...),
            "source": (connector.source, ...),
        },
        extra=[VolumeRunSpec, PythonRunSpec],
        connectors=READERS,
    )
)


def parse_spec(text: str) -> RunSpec:
    """Raises ValidationError when the spec is not valid."""
    return _RUN_SPEC.validate_json(text)


class TableResult(Strict):
    name: str
    # Rows written in this run: all of them for replace, only new or changed ones otherwise.
    rows: int


class IngestResult(Strict):
    """What a succeeded run into tables reports as its `result`."""

    tables: list[TableResult]


class FilesCopied(Strict):
    """How one item's files went."""

    name: str
    copied: int = 0
    # The copy is up to date: same etag, or not older than the file and of its size.
    skipped: int = 0
    failed: int = 0


class FilesResult(Strict):
    """What a run into a volume reports as its `result`, failed or not."""

    files: list[FilesCopied]


class RunResult(Strict):
    status: Literal["succeeded", "failed"]
    # The orchestrator keeps it as given; the control plane reads it.
    result: IngestResult | FilesResult | None = None
    # Why the run failed, safe to show to users: secrets from the spec are removed.
    error: str | None = None
