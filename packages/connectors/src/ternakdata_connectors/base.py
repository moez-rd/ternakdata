"""What a connector is: its models, its probe for the control plane, and its reader for the
dlt runner. Each kind of connection is one connector, in a folder of its own."""

import operator
import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any, ClassVar, Literal, Self, get_args

from pydantic import BaseModel, ConfigDict, TypeAdapter

if TYPE_CHECKING:
    from dlt.sources import DltSource

# What a connector can do. check: connect and sign in (every connector). list_objects: list
# the tables it may read, with their columns and keys. sample: read the first page of one
# item. incremental: read only what changed since the last run (an item's `cursor`). merge:
# upsert rows by primary key (an item's `mode`).
Capability = Literal["check", "list_objects", "sample", "incremental", "merge"]

# What a connector reads. rows: each item into a table of its name. files: each item's files
# into a folder of its name in a volume; list_objects lists folders, sample lists files.
Reads = Literal["rows", "files"]


class Settings(BaseModel):
    """How to reach the external system, without the secret: a connection's settings."""

    model_config = ConfigDict(extra="forbid")

    @abstractmethod
    def address(self) -> str:
        """Where the system is, as people write it: host:port/database, a base URL."""

    def needs_secret(self) -> bool:
        """Whether the connection has a secret with these settings."""
        return True

    def keeps_secret(self, old: Self) -> bool:
        """Whether the secret saved with `old` may still be sent with these settings: never to
        another system than it was given for. By default, only to the same address."""
        return self.address() == old.address()


class Source(BaseModel):
    """What an ingestion reads through a connection: a list of items (tables, resources), each
    copied into the table of its name, and what they share (such as a schema)."""

    model_config = ConfigDict(extra="forbid")

    # The field that lists the items: models that each have a `name`.
    items_field: ClassVar[str]
    # The field that list_objects lists within, such as a PostgreSQL schema. None: no such field.
    scope_field: ClassVar[str | None] = None

    @property
    def table_names(self) -> list[str]:
        """The tables a run writes, one per item, in order."""
        return [item.name for item in getattr(self, self.items_field)]

    @classmethod
    def item_model(cls) -> type[BaseModel]:
        """The model of one item."""
        (item,) = get_args(cls.model_fields[cls.items_field].annotation)
        return item

    @classmethod
    def scope(cls, value: str | None) -> Any:
        """`value` as the scope field takes it, or the field's default when None. Raises
        ValidationError for a value it does not take."""
        if cls.scope_field is None:
            return None
        field = cls.model_fields[cls.scope_field]
        if value is None:
            return field.get_default(call_default_factory=True)
        # Annotated[type, *constraints], built from values.
        constrained: Any = operator.getitem(Annotated, (field.annotation, *field.metadata))
        adapter = TypeAdapter[Any](constrained)
        return adapter.validate_python(value)


@dataclass(frozen=True)
class Secret:
    """What a connection's one secret is."""

    label: str  # its field's name in the console, such as Password
    description: str
    # False: only some settings need one, as Settings.needs_secret says.
    always: bool = True


@dataclass(frozen=True)
class Options:
    """What the deployment allows connectors."""

    # Whether requests may go to private addresses (loopback, private networks).
    allow_private: bool = False


class SourceError(Exception):
    """The external system could not be reached or refused us. The message is safe to show."""


class UnsupportedError(Exception):
    """The connector cannot do this."""


class RequestError(Exception):
    """What was asked does not fit the connector, such as a child resource without its parent.
    The message is safe to show."""


@dataclass(frozen=True)
class SourceColumn:
    name: str
    type: str  # as the source database writes it, e.g. "numeric(12,2)"
    nullable: bool


@dataclass(frozen=True)
class SourceObject:
    """A table the connection may read, as list_objects finds it."""

    name: str
    columns: Sequence[SourceColumn]
    primary_key: Sequence[str]  # column names, in key order; empty without a primary key


@dataclass(frozen=True)
class Sample:
    """The first page of what a source holds."""

    url: str  # without the secret
    data_selector: str | None  # where the rows were found; None: the body itself
    rows: Sequence[Mapping[str, Any]]  # the first few
    row_count: int  # on the page


class Probe[S: Settings](ABC):
    """What the control plane does with a connection, without dlt: one method per capability
    it has (check, list_objects, sample). Raises SourceError when the system fails,
    RequestError for a request that does not fit, and UnsupportedError for what the connector
    cannot do."""

    @abstractmethod
    async def check(self, settings: S, secret: str | None, /) -> None:
        """Connects and signs in."""

    async def list_objects(
        self, settings: S, secret: str | None, scope: Any, /
    ) -> list[SourceObject]:
        """The objects the connection may read, within `scope` (as the source's scope field
        takes it), by name."""
        raise UnsupportedError("list objects")

    async def sample(self, settings: S, secret: str | None, item: Any, parent: Any, /) -> Sample:
        """The first page of `item` (of the source's item model); for a child item, of the
        first row of `parent`."""
        raise UnsupportedError("sample")


@dataclass(frozen=True)
class Connector[S: Settings, R: Source]:
    """One kind of connection. Lists itself in registry.py."""

    kind: str  # stored in connections.kind: never rename it
    title: str
    settings: type[S]
    secret: Secret
    # What it can do. The API and the console offer only these actions and controls.
    capabilities: frozenset[Capability]
    # Builds the probe. Imports the probe module, and its dependencies, only when called.
    probe: Callable[[Options], Probe[S]]
    # What an ingestion reads through it. None, with no `read`: only code reads the
    # connection, in a Python ingestion.
    source: type[R] | None = None
    # Builds the dlt source that reads `source`. Imports dlt only when called. For files,
    # each resource gives dlt's file items, whose bytes are read when asked for, each with
    # an `etag` that changes when the file does.
    read: Callable[[S, str | None, R, Options], DltSource] | None = None
    reads: Reads = "rows"

    def __post_init__(self) -> None:
        if (self.source is None) != (self.read is None):
            raise ValueError(f"Connector {self.kind} has a source without a read, or the reverse")
        if self.readable and "check" not in self.capabilities:
            raise ValueError(f"Connector {self.kind} lacks the check capability")

    @property
    def readable(self) -> bool:
        """Whether ingestions read through it, or only code (a Python ingestion)."""
        return self.read is not None

    @property
    def reader(self) -> type[R]:
        """Its source model. Raises UnsupportedError for a connector only code reads."""
        if self.source is None:
            raise UnsupportedError(f"{self.title} connections are read only by code")
        return self.source

    def read_source(
        self, settings: S, secret: str | None, source: R, options: Options
    ) -> DltSource:
        """The dlt source that reads `source`. Raises UnsupportedError for a connector only
        code reads."""
        if self.read is None:
            raise UnsupportedError(f"{self.title} connections are read only by code")
        return self.read(settings, secret, source, options)

    def lacking(self, source: R) -> str | None:
        """What `source` asks of the connector beyond its capabilities, said for people, or
        None: a cursor without incremental, a merge without merge."""
        for item in getattr(source, source.items_field):
            if getattr(item, "cursor", None) is not None and "incremental" not in self.capabilities:
                return f"{item.name}: {self.title} cannot read only what changed (a cursor)"
            if getattr(item, "mode", None) == "merge" and "merge" not in self.capabilities:
                return f"{item.name}: {self.title} cannot merge"
        return None

    @property
    def name(self) -> str:
        """The kind in CamelCase, as API schema names start with it: rest_api is RestApi."""
        return "".join(part.capitalize() for part in re.split(r"[_-]", self.kind))
