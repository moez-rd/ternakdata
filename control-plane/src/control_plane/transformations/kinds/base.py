from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel


@dataclass(frozen=True)
class SpecParts:
    """What every kind's runner spec is built from."""

    name: str  # names the transformation in the runner's logs
    code: dict[str, Any]  # the code source's part, with its secret
    auth: dict[str, Any]  # the run token, and where to renew it
    spark: dict[str, Any]  # where to run, and the catalogs its Spark has
    output_uri: str  # where the run keeps its output, for a kind whose runs keep one


@dataclass(frozen=True)
class Catalogs:
    """The catalogs of the project a run's Spark has besides its transformation's own: by
    name in SQL. The run may write them all."""

    reads: frozenset[str] = field(default_factory=frozenset)
    writes: frozenset[str] = field(default_factory=frozenset)


def every_catalog(settings: Any) -> None:
    """A kind's `catalogs` when its runs have every active catalog of the project."""
    return None


def as_asked[S, R](settings: S, request: R) -> R:
    """A kind's `check_request` when its run requests need nothing of its settings."""
    return request


@dataclass(frozen=True)
class TransformationKind[S: BaseModel, R: BaseModel]:
    kind: str  # stored in transformations.kind: never rename it
    title: str
    # The runner that runs it: `<runner>-runner` in the runner image.
    runner: str
    settings: type[S]
    # What one run is asked to do: the run's (and a job's) parameters.
    run_request: type[R]
    # The runner's spec for one run. Holds secrets.
    spec: Callable[[SpecParts, S, R], dict[str, Any]]
    # Why a code source's main file (a path in the code) cannot be this kind's, with these
    # settings; None when it can.
    check_main: Callable[[S, str], str | None]
    # The catalogs its runs get besides their own; None: every active catalog of the
    # project.
    catalogs: Callable[[S], Catalogs | None] = every_catalog
    # The run request as the run keeps it, checked against the settings. Raises
    # ValueError, whose message is safe to show.
    check_request: Callable[[S, R], R] = as_asked
    # Whether its runs keep an output (runs/outputs.py): a notebook's executed notebook.
    output: bool = False
