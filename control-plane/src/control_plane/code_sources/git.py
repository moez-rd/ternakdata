"""A Git repository: one branch or tag of it, cloned at each run."""

from typing import Annotated, Any, Literal

from pydantic import Field

from control_plane.code_sources.base import (
    CodeSource,
    CodeSourceSettings,
    PublishedCode,
    SecretInfo,
)


class GitSettings(CodeSourceSettings):
    kind: Literal["git"]
    # The same rules as the runners': settings that save, run.
    url: Annotated[str, Field(pattern=r"^https?://\S+$", max_length=500)] = Field(
        title="Repository URL", description="https:// (or http://) URL to clone from"
    )
    ref: Annotated[str, Field(pattern=r"^[A-Za-z0-9._][A-Za-z0-9._/-]*$", max_length=255)] = Field(
        default="main", title="Branch or tag"
    )
    username: Annotated[str, Field(max_length=100)] | None = Field(
        default=None,
        title="User name",
        description="For a private repository, sent with the token; most Git servers take any",
    )

    def location(self, workspace: str | None) -> str:
        return f"{self.url} @ {self.ref}"

    def keeps_secret(self, old: CodeSourceSettings) -> bool:
        # A token was given for one server: never send it to another.
        return isinstance(old, GitSettings) and self.url == old.url

    def runner_spec(self, secret: str | None, published: PublishedCode | None) -> dict[str, Any]:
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
