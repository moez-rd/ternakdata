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
    main: str | None  # the file the run runs, for a kind whose runs run one
    output_uri: str | None  # where the run keeps its output, for a run that keeps one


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
    # The run request as the run keeps it, checked against the settings. Raises
    # ValueError, whose message is safe to show.
    check_request: Callable[[S, R], R] = as_asked
    # The file a run runs with these settings, for a kind whose runs run one file. A run of
    # published code runs its version's instead.
    main: Callable[[S], str] | None = None
