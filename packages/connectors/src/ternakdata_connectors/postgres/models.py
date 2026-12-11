from typing import Annotated, ClassVar, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from ternakdata_connectors.base import Settings, Source
from ternakdata_connectors.sql import SqlTable
from ternakdata_connectors.types import Identifier, unique

SslMode = Literal["disable", "allow", "prefer", "require", "verify-ca", "verify-full"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=63)]


class PostgresSettings(Settings):
    host: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)] = (
        Field(description="As the control plane and the runner reach it")
    )
    port: int = Field(default=5432, ge=1, le=65535)
    database: Name
    user: Name = Field(description="Best one that may only read the tables to copy")
    sslmode: SslMode = Field(
        default="prefer",
        title="TLS (sslmode)",
        description="As libpq's sslmode. verify-full checks the server's certificate and name",
    )

    def address(self) -> str:
        return f"{self.host}:{self.port}/{self.database}"

    def keeps_secret(self, old: Self) -> bool:
        # The password is the user's on that server: never send it to another.
        return (self.host, self.port, self.user) == (old.host, old.port, old.user)


PostgresTable = SqlTable


class PostgresSource(Source):
    items_field: ClassVar[str] = "tables"
    scope_field: ClassVar[str | None] = "db_schema"

    db_schema: Identifier = Field(
        default="public", title="Schema", description="The PostgreSQL schema"
    )
    tables: Annotated[list[PostgresTable], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def _check(self) -> Self:
        unique(self.table_names, "table")
        return self
