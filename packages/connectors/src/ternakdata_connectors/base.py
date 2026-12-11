"""What a connector is: its models, its probe for the control plane, and its reader for the
ingest runner. Each kind of connection is one connector, in a folder of its own."""

import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Self

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from dlt.sources import DltSource


class Settings(BaseModel):
    """How to reach the external system, without the secret: a connection's settings."""

    model_config = ConfigDict(extra="forbid")

    def needs_secret(self) -> bool:
        """Whether the connection has a secret with these settings."""
        return True

    def keeps_secret(self, old: Self) -> bool:
        """Whether the secret saved with `old` still fits these settings."""
        return True


class Source(BaseModel):
    """What an ingestion reads through a connection. Each item becomes a table."""

    model_config = ConfigDict(extra="forbid")

    @property
    @abstractmethod
    def table_names(self) -> list[str]:
        """The tables a run writes, one per item, in order."""


@dataclass(frozen=True)
class Secret:
    """What a connection's one secret is."""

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


@dataclass(frozen=True)
class SourceColumn:
    name: str
    type: str  # as the source database writes it, e.g. "numeric(12,2)"
    nullable: bool


@dataclass(frozen=True)
class SourceTable:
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
    """What the control plane does with a connection, without dlt. Raises SourceError when the
    system fails, and UnsupportedError for what the connector cannot do."""

    @abstractmethod
    async def check(self, settings: S, secret: str | None) -> None:
        """Connects and signs in."""

    async def list_tables(self, settings: S, secret: str | None, schema: str) -> list[SourceTable]:
        """The tables in `schema` the connection may read, by name."""
        raise UnsupportedError("list tables")

    async def sample(self, settings: S, secret: str | None, resource: Any, parent: Any) -> Sample:
        """The first page of `resource`; for a child resource, of the first row of `parent`."""
        raise UnsupportedError("sample")


@dataclass(frozen=True)
class Connector[S: Settings, R: Source]:
    """One kind of connection. Lists itself in registry.py."""

    kind: str  # stored in connections.kind: never rename it
    title: str
    settings: type[S]
    source: type[R]
    secret: Secret
    # Builds the probe. Imports the probe module, and its dependencies, only when called.
    probe: Callable[[Options], Probe[S]]
    # Builds the dlt source that reads `source`. Imports dlt only when called.
    read: Callable[[S, str | None, R, Options], DltSource]

    @property
    def name(self) -> str:
        """The kind in CamelCase, as API schema names start with it: rest_api is RestApi."""
        return "".join(part.capitalize() for part in re.split(r"[_-]", self.kind))
