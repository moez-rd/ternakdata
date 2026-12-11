"""A Git repository: one branch or tag of it, cloned at each run."""

from typing import Annotated, Any, Literal, Self

from pydantic import Field

from control_plane.errors import InvalidRequestError
from control_plane.transformations.code_sources.base import (
    CodeSource,
    CodeSourceSettings,
    SecretInfo,
)


class GitSettings(CodeSourceSettings):
    kind: Literal["git"]
    # The same rules as the runners': settings that save, run.
    url: Annotated[str, Field(pattern=r"^(https?|file)://\S+$", max_length=500)] = Field(
        title="Repository URL",
        description="https:// (or http://) URL to clone from. file:// works only where the "
        "control plane allows local repositories",
    )
    ref: Annotated[str, Field(pattern=r"^[A-Za-z0-9._][A-Za-z0-9._/-]*$", max_length=255)] = Field(
        default="main", title="Branch or tag"
    )
    username: Annotated[str, Field(max_length=100)] | None = Field(
        default=None,
        title="User name",
        description="For a private repository, sent with the token; most Git servers take any",
    )

    def location(self) -> str:
        return f"{self.url} @ {self.ref}"

    def keeps_secret(self, old: Self) -> bool:
        # A token was given for one server: never send it to another.
        return self.url == old.url

    def check(self, *, allow_local: bool) -> None:
        if self.url.startswith("file://") and not allow_local:
            raise InvalidRequestError(
                "Local repositories (file://) are not allowed here: use an https:// URL"
            )

    def runner_spec(self, secret: str | None) -> dict[str, Any]:
        return {
            "kind": "git",
            "url": self.url,
            "ref": self.ref,
            "username": self.username,
            "token": secret,
        }


GIT = CodeSource(
    kind="git",
    title="Git repository",
    settings=GitSettings,
    secret=SecretInfo("Access token", "For a private repository. Never shown again"),
)
