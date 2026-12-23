"""Every code source, by kind. Adding one is a module and a line in CODE_SOURCES."""

import operator
import uuid
from functools import reduce
from typing import TYPE_CHECKING, Annotated, Any

from pydantic import Field, TypeAdapter

from control_plane.code_sources.base import CodeSource, CodeSourceSettings
from control_plane.code_sources.git import GIT
from control_plane.code_sources.workspace import WORKSPACE
from control_plane.ids import short_id

CODE_SOURCES: dict[str, CodeSource] = {source.kind: source for source in [GIT, WORKSPACE]}


def _union() -> Any:
    models = [source.settings for source in CODE_SOURCES.values()]
    if len(models) == 1:
        return models[0]
    return operator.getitem(Annotated, (reduce(operator.or_, models), Field(discriminator="kind")))


if TYPE_CHECKING:
    Code = CodeSourceSettings
else:
    # The settings of any code source, told apart by `kind`.
    Code = _union()

CODE: TypeAdapter[CodeSourceSettings] = TypeAdapter(Code)


def stored_code(code: CodeSourceSettings) -> dict[str, Any]:
    """The code as a target's `code` column keeps it: without the workspace, which
    targets.workspace_id keeps."""
    return code.model_dump(mode="json", exclude={"workspace_id"})


def code_settings[T: CodeSourceSettings](
    model: TypeAdapter[T], stored: dict[str, Any], workspace_id: uuid.UUID | None
) -> T:
    """A target's stored `code`, and the workspace it is in, as its code source's `model`."""
    if workspace_id is None:
        return model.validate_python(stored)
    return model.validate_python(stored | {"workspace_id": short_id(workspace_id)})
