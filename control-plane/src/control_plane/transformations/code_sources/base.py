from dataclasses import dataclass
from typing import Any, Self

from pydantic import BaseModel, ConfigDict


class CodeSourceSettings(BaseModel):
    """Where the code is, without the secret. Each kind has a `kind` field of its own."""

    model_config = ConfigDict(extra="forbid")

    def location(self) -> str:
        """Where the code is, as people write it."""
        raise NotImplementedError

    def keeps_secret(self, old: Self) -> bool:
        """Whether the secret saved with `old` may still be sent with these settings."""
        return True

    def check(self, *, allow_local: bool) -> None:
        """Raises InvalidRequestError for settings this deployment does not allow."""

    def runner_spec(self, secret: str | None) -> dict[str, Any]:
        """The `code` field of a runner's spec. Holds the secret."""
        raise NotImplementedError


@dataclass(frozen=True)
class SecretInfo:
    label: str  # its field's name in a form
    description: str


@dataclass(frozen=True)
class CodeSource:
    kind: str  # stored in transformations.code_source: never rename it
    title: str
    settings: type[CodeSourceSettings]
    secret: SecretInfo
