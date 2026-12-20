"""Every transformation kind, by kind. Adding one is a module and a line in KINDS."""

import operator
from collections.abc import Callable
from functools import reduce
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, Field, create_model

from control_plane.transformations.kinds.base import TransformationKind
from control_plane.transformations.kinds.dbt import DBT
from control_plane.transformations.kinds.notebook import NOTEBOOK
from control_plane.transformations.kinds.python import PYTHON

KINDS: dict[str, TransformationKind[Any, Any]] = {
    kind.kind: kind for kind in [DBT, PYTHON, NOTEBOOK]
}


def kind_of(kind: str) -> TransformationKind[Any, Any]:
    return KINDS[kind]


def variants(
    base: type[BaseModel], suffix: str, fields: Callable[[TransformationKind[Any, Any]], Any]
) -> Any:
    """A union of models, one per kind, told apart by `kind`: each subclasses `base`, is
    named <Kind><suffix> (DbtTransformationCreate), and takes the fields `fields` gives."""
    models = []
    for kind in KINDS.values():
        literal: Any = operator.getitem(Literal, kind.kind)
        name = f"{kind.kind.capitalize()}{suffix}"
        models.append(
            create_model(
                name,
                __base__=base,
                __module__=base.__module__,
                kind=(literal, ...),
                **fields(kind),
            )
        )
    if len(models) == 1:
        return models[0]
    return operator.getitem(Annotated, (reduce(operator.or_, models), Field(discriminator="kind")))


def _run_requests() -> Any:
    models = [kind.run_request for kind in KINDS.values()]
    return models[0] if len(models) == 1 else reduce(operator.or_, models)


if TYPE_CHECKING:
    TransformationRunRequest = BaseModel
else:
    # What a run of any kind is asked to do. The run's own kind checks it again.
    TransformationRunRequest = _run_requests()
