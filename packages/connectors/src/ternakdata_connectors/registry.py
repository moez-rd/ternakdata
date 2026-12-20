"""Every connector, by kind, and the models built from them for each kind.

Adding a connector is one line in CONNECTORS.
"""

import operator
from collections.abc import Callable, Mapping, Sequence
from functools import reduce
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, create_model

from ternakdata_connectors.base import Connector, Options, Probe
from ternakdata_connectors.custom import CUSTOM
from ternakdata_connectors.mysql import MYSQL
from ternakdata_connectors.postgres import POSTGRES
from ternakdata_connectors.rest_api import REST_API
from ternakdata_connectors.s3 import S3

CONNECTORS: dict[str, Connector[Any, Any]] = {
    connector.kind: connector
    for connector in [
        POSTGRES,
        MYSQL,
        REST_API,
        S3,
        CUSTOM,
    ]
}
# The connectors ingestions read through. The others only hold settings and a secret for
# code: a Python ingestion's.
READERS: dict[str, Connector[Any, Any]] = {
    kind: connector for kind, connector in CONNECTORS.items() if connector.readable
}


def connector(kind: str) -> Connector[Any, Any]:
    """The connector of `kind`. Raises KeyError for an unknown kind."""
    try:
        return CONNECTORS[kind]
    except KeyError:
        raise KeyError(f"No connector of kind '{kind}'") from None


def probes(options: Options) -> dict[str, Probe[Any]]:
    """A probe of every connector, by kind."""
    return {kind: connector.probe(options) for kind, connector in CONNECTORS.items()}


def variants(
    base: Callable[[Connector[Any, Any]], type[BaseModel]],
    suffix: str,
    fields: Callable[[Connector[Any, Any]], dict[str, Any]] = lambda connector: {},
    extra: Sequence[type[BaseModel]] = (),
    connectors: Mapping[str, Connector[Any, Any]] = CONNECTORS,
) -> Any:
    """A union of models, one per connector, told apart by `kind`.

    Each subclasses the model `base` gives for its connector. It is named <connector
    name><suffix>, such as PostgresConnectionRead, has `kind` fixed to its connector's, and
    takes the fields `fields` gives as (type, default) pairs. `extra` models, each with a
    `kind` of its own, join the union. `connectors` limits it, such as to READERS. Use the
    union as a type at runtime: type checkers see none of it.
    """
    models: list[type[BaseModel]] = []
    for connector in connectors.values():
        parent = base(connector)
        # Literal[kind], built from a value.
        kind: Any = operator.getitem(Literal, connector.kind)
        definitions: dict[str, Any] = {"kind": (kind, ...), **fields(connector)}
        name = f"{connector.name}{suffix}"
        models.append(
            create_model(name, __base__=parent, __module__=parent.__module__, **definitions)
        )
    models += extra
    if len(models) == 1:
        return models[0]
    return operator.getitem(Annotated, (any_of(models), Field(discriminator="kind")))


def any_of(types: list[Any]) -> Any:
    """The union of `types`, built at runtime."""
    return reduce(operator.or_, types)
