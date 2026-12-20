from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ternakdata_connectors.base import Settings
from ternakdata_connectors.types import Identifier


class Value(BaseModel):
    """One setting the code gets, by name."""

    model_config = ConfigDict(extra="forbid")

    name: Identifier
    value: str = Field(max_length=2000)


class CustomSettings(Settings):
    """What a Python ingestion's code gets as `settings`: names and values, such as a base
    URL. Not secret: every member of the project sees them."""

    values: list[Value] = Field(
        default=[], max_length=20, description="Given to the code as settings, by name"
    )
    has_secret: bool = Field(
        default=True, title="Secret", description="Whether the connection keeps a secret"
    )

    @model_validator(mode="after")
    def _check_names(self) -> Self:
        names = [value.name for value in self.values]
        if len(names) != len(set(names)):
            raise ValueError("each value has a name of its own")
        return self

    def address(self) -> str:
        return ""

    def needs_secret(self) -> bool:
        return self.has_secret

    def keeps_secret(self, old: Self) -> bool:
        # No address to keep it to: the code decides where the secret goes.
        return True

    def as_dict(self) -> dict[str, str]:
        """The values as the code gets them."""
        return {value.name: value.value for value in self.values}
