from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel


@dataclass(frozen=True)
class SpecParts:
    """What every kind's runner spec is built from."""

    name: str  # names the transformation in the runner's logs
    code: dict[str, Any]  # the code source's part, with its secret
    auth: dict[str, Any]  # the run token, and where to renew it
    spark: dict[str, Any]  # where to run, and the project's active catalogs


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
