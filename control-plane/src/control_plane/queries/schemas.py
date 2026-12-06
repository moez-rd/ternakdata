from typing import Any

from pydantic import BaseModel, ConfigDict, Field

# The most rows one query returns. Bigger results belong in a table, not a response.
MAX_ROWS = 10_000


class QueryRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sql: str = Field(min_length=1, max_length=100_000)
    max_rows: int = Field(default=1000, ge=1, le=MAX_ROWS)


class ResultColumnRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    type: str = Field(description="Spark SQL type")


class QueryResultRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    columns: list[ResultColumnRead]
    rows: list[list[Any]] = Field(
        description="Values by column position. Decimals, dates and times are strings, "
        "binary values base64."
    )
    truncated: bool = Field(description="True when the query had more rows than max_rows")
