from dataclasses import dataclass
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict


@dataclass(frozen=True)
class PublishedCode:
    """A published version's files, as a run gets them."""

    version: int
    # Its main file, relative to the version's folder.
    main: str
    # Text, by path relative to the version's folder.
    files: dict[str, str]
    # The hash of its built environment, which the run's container mounts; None without one.
    environment: str | None = None


class CodeSourceSettings(BaseModel):
    """Where the code is, without the secret. Each kind has a `kind` field of its own."""

    model_config = ConfigDict(extra="forbid")

    # Whether runs run only what was published (a TargetVersion), never the
    # live code.
    published: ClassVar[bool] = False

    def location(self, workspace: str | None) -> str:
        """Where the code is, as people write it. `workspace` is the name of the workspace
        it is in, if any."""
        raise NotImplementedError

    def keeps_secret(self, old: CodeSourceSettings) -> bool:
        """Whether the secret saved with `old` may still be sent with these settings."""
        return True

    def runner_spec(self, secret: str | None, published: PublishedCode | None) -> dict[str, Any]:
        """The `code` field of a runner's spec. Holds the secret. `published` is the
        version the run runs, for a code source that is published."""
        raise NotImplementedError


@dataclass(frozen=True)
class SecretInfo:
    label: str  # its field's name in a form
    description: str


@dataclass(frozen=True)
class CodeSource:
    kind: str  # stored in the `kind` of transformations.code and scripts.code: never rename it
    title: str
    settings: type[CodeSourceSettings]
    # None: the code source takes no secret.
    secret: SecretInfo | None
