"""Setting where a target's code is, and the secret of its code source, such as a Git access
token: sealed for the target's row, and only opened for the spec of a run."""

from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.code_sources.base import CodeSourceSettings
from control_plane.code_sources.registry import CODE_SOURCES, stored_code
from control_plane.code_sources.workspace import WorkspaceSettings
from control_plane.errors import InvalidRequestError
from control_plane.projects.models import Project
from control_plane.sealing import SecretBox
from control_plane.targets.models import CodeTarget
from control_plane.workspaces.service import find_code_workspace


async def set_code(
    session: AsyncSession, project: Project, target: CodeTarget, code: CodeSourceSettings
) -> None:
    """Changes where the code is, or sets it for a new target, and saves nothing. Drops a
    secret that may not be sent there."""
    workspace = None
    if isinstance(code, WorkspaceSettings):
        workspace = await find_code_workspace(session, project, code.workspace_id)
    if target.sealed_code_secret is not None and not code.keeps_secret(target.code_source()):
        # The secret was given for other code: never send it there.
        target.sealed_code_secret = None
    target.code = stored_code(code)
    target.workspace = workspace


def set_code_secret(target: CodeTarget, secret_box: SecretBox, given: SecretStr) -> None:
    """Seals the secret for the target's row, which has its id and its code by now. An empty
    one removes it."""
    secret = given.get_secret_value()
    source = target.code["kind"]
    if secret and CODE_SOURCES[source].secret is None:
        raise InvalidRequestError(f"Code from a {source} takes no secret")
    target.sealed_code_secret = (
        secret_box.seal({"secret": secret}, target.id.bytes) if secret else None
    )


def code_secret_of(target: CodeTarget, secret_box: SecretBox) -> str | None:
    """The decrypted secret of the code source, or None when none is saved.

    Raises UnreadableSecretError when a saved secret cannot be decrypted.
    """
    secret = CODE_SOURCES[target.code["kind"]].secret
    if target.sealed_code_secret is None or secret is None:
        return None
    secrets = secret_box.open_for(
        target.sealed_code_secret,
        target.id.bytes,
        f"The {secret.label.lower()} of {target.noun} '{target.display_name}'",
    )
    return secrets["secret"]
