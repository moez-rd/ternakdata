"""A Python ingestion's code: the published version's files, written to a folder of the
run's own, and the dlt source the main file's function gives.

The code runs in the runner's process, as a connector does: it may do what the run may do,
which is what its owner published it for. It gets the connection's settings and secret, the
version's packages after the runner's own, and the internet.
"""

import importlib.util
import inspect
import os
import sys
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any

import dlt
from dlt.extract import DltResource
from dlt.sources import DltSource

from dlt_runner.spec import PythonRunSpec

# Where the orchestrator mounts the version's packages, when it has any (requirements.txt).
ENVIRONMENT = Path("/environment")


class CodeError(Exception):
    """The code gives no dlt source as it should. The message is safe to show."""


@contextmanager
def code_source(spec: PythonRunSpec) -> Generator[DltSource]:
    """The dlt source the code gives, while the run lasts: its files stay on disk, and the
    process works in the main file's folder, as `python <main>` would."""
    with tempfile.TemporaryDirectory(prefix="ternakdata-code-") as root:
        top = Path(root)
        for path, text in spec.code.files.items():
            file = top / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding="utf-8")
        main = top / spec.source.main
        # The main file's folder first, so its modules import; the version's packages
        # last, so they never replace what the runner needs.
        sys.path.insert(0, str(main.parent))
        if ENVIRONMENT.is_dir():
            sys.path.append(str(ENVIRONMENT))
        cwd = Path.cwd()
        os.chdir(main.parent)
        try:
            function = _function(_import(main), spec.source.function, spec.source.main)
            yield as_source(function(**arguments(function, spec)), spec.ingestion)
        finally:
            os.chdir(cwd)


def arguments(function: Any, spec: PythonRunSpec) -> dict[str, Any]:
    """What the function is called with: `settings` and `secret`, those of them it takes."""
    given = {
        "settings": dict(spec.connection.settings) if spec.connection is not None else {},
        "secret": spec.secret.get_secret_value() if spec.secret is not None else None,
    }
    parameters = inspect.signature(function).parameters
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        return given
    return {name: value for name, value in given.items() if name in parameters}


def as_source(value: Any, name: str) -> DltSource:
    """What the function gave, as a dlt source: a source as it is, and a resource or a list
    of them as one source."""
    if isinstance(value, DltSource):
        return value
    resources = list(value) if isinstance(value, list | tuple) else [value]
    if not resources or not all(isinstance(item, DltResource) for item in resources):
        raise CodeError(
            "The function gives no dlt source: return a @dlt.source, a @dlt.resource or a "
            "list of resources"
        )

    @dlt.source(name=name)
    def given() -> list[DltResource]:
        return resources

    return given()


def _import(main: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(main.stem, main)
    if spec is None or spec.loader is None:
        raise CodeError(f"{main.name} cannot be imported")
    module = importlib.util.module_from_spec(spec)
    sys.modules[main.stem] = module
    spec.loader.exec_module(module)
    return module


def _function(module: ModuleType, name: str, main: str) -> Any:
    function = getattr(module, name, None)
    if not callable(function):
        raise CodeError(f"{main} has no function {name}")
    return function
