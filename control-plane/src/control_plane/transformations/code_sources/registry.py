"""Every code source, by kind. Adding one is a module and a line in CODE_SOURCES."""

import operator
from functools import reduce
from typing import TYPE_CHECKING, Annotated, Any

from pydantic import Field, TypeAdapter

from control_plane.transformations.code_sources.base import CodeSource, CodeSourceSettings
from control_plane.transformations.code_sources.git import GIT
from control_plane.transformations.code_sources.workspace import WORKSPACE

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

_adapter: TypeAdapter[CodeSourceSettings] = TypeAdapter(Code)


def code_settings(data: dict[str, Any]) -> CodeSourceSettings:
    """A transformation's saved `code`, as its code source's model."""
    return _adapter.validate_python(data)
