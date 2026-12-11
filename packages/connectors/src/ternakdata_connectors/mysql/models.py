import ssl
from typing import Annotated, Any, ClassVar, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from ternakdata_connectors.base import Settings, Source
from ternakdata_connectors.sql import SqlTable
from ternakdata_connectors.types import unique

TlsMode = Literal["disable", "prefer", "require", "verify-full"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class MysqlSettings(Settings):
    host: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)] = (
        Field(description="As the control plane and the runner reach it")
    )
    port: int = Field(default=3306, ge=1, le=65535)
    database: Name = Field(description="The database (schema) whose tables to copy")
    user: Name = Field(description="Best one that may only read the tables to copy")
    tls: TlsMode = Field(
        default="prefer",
        title="TLS",
        description="prefer: encrypt when the server can. require: encrypt, without checking "
        "the certificate. verify-full: check the server's certificate and name",
    )

    def address(self) -> str:
        return f"{self.host}:{self.port}/{self.database}"

    def keeps_secret(self, old: Self) -> bool:
        # The password is the user's on that server: never send it to another.
        return (self.host, self.port, self.user) == (old.host, old.port, old.user)

    def connect_args(self) -> dict[str, Any]:
        """The TLS arguments of pymysql.connect."""
        match self.tls:
            case "disable":
                return {"ssl_disabled": True}
            case "prefer":
                return {}
            case "require":
                return {"ssl": {"check_hostname": False}}
            case "verify-full":
                # The system's CAs, with the host name checked. PyMySQL's own ssl_verify_*
                # options check no name unless given a CA file.
                return {"ssl": ssl.create_default_context()}


class MysqlSource(Source):
    items_field: ClassVar[str] = "tables"

    tables: Annotated[list[SqlTable], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def _check(self) -> Self:
        unique(self.table_names, "table")
        return self
