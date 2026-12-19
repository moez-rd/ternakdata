"""requirements.txt: checked, then resolved into a lockfile, wheels only.

Resolving runs `uv pip compile` in the control plane, on what people wrote, so it gets
only plain requirements (no options, paths, URLs or variables), never builds a package
(`--only-binary :all:`), and none of the control plane's environment.
"""

import hashlib
import os
import platform
import re
import tempfile
from collections.abc import Iterator
from datetime import timedelta

import anyio
from packaging.requirements import InvalidRequirement, Requirement
from uv import find_uv_bin

from control_plane.errors import InvalidRequestError, UpstreamError

# Its place in a version's folder.
REQUIREMENTS = "requirements.txt"
# The runner image's Python (runners/Dockerfile), and the newest manylinux uv knows: the
# image's Debian has a newer glibc.
PYTHON_VERSION = "3.15"
MANYLINUX = "manylinux_2_40"
RESOLVE_TIMEOUT = timedelta(minutes=2)
# Where packages come from: uv's default, PyPI. Tests point it at a folder of wheels.
INDEX: list[str] = []
# What uv may see of the control plane's environment: none of its secrets.
_PASSED_ON = (
    "PATH",
    "HOME",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "TMPDIR",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "no_proxy",
)
_ARCHITECTURES = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}


def parse(text: str) -> list[str]:
    """The requirements of a requirements.txt, normalized, one per package line.

    Raises InvalidRequestError for a line that is not a plain requirement: an option (-r,
    --index-url), a path, a URL or a variable.
    """
    requirements = []
    for number, line in _lines(text):
        line = re.sub(r"(^|\s)#.*$", "", line).strip()
        if not line:
            continue
        where = f"{REQUIREMENTS}, line {number}"
        if line.startswith("-"):
            raise InvalidRequestError(
                f"{where}: options such as {line.split()[0]} are not allowed: list packages only"
            )
        if "${" in line:
            raise InvalidRequestError(f"{where}: variables are not allowed")
        try:
            requirement = Requirement(line)
        except InvalidRequirement as error:
            raise InvalidRequestError(f"{where} is not a package requirement: {error}") from None
        if requirement.url:
            raise InvalidRequestError(
                f"{where}: packages from a URL are not allowed: name them as on PyPI"
            )
        requirements.append(str(requirement))
    return requirements


def target_platform() -> str:
    """The platform runs run on: Linux on this machine's architecture, which is the run
    containers' when the control plane runs on the same Docker Engine."""
    machine = platform.machine().lower()
    architecture = _ARCHITECTURES.get(machine)
    if architecture is None:
        raise InvalidRequestError(f"Packages cannot be resolved on a {machine} machine")
    return f"{architecture}-{MANYLINUX}"


async def resolve(requirements: list[str]) -> str:
    """The lockfile of `requirements`: every package pinned, with its wheels' hashes.

    Raises InvalidRequestError with the resolver's message when they cannot be resolved
    with wheels, and UpstreamError when resolving takes longer than RESOLVE_TIMEOUT.
    """
    target = target_platform()
    with tempfile.TemporaryDirectory() as folder:
        await anyio.Path(folder, REQUIREMENTS).write_text("\n".join(requirements) + "\n")
        command = [
            find_uv_bin(),
            "pip",
            "compile",
            REQUIREMENTS,
            "--only-binary",
            ":all:",
            "--python-version",
            PYTHON_VERSION,
            "--python-platform",
            target,
            "--generate-hashes",
            "--no-header",
            "--no-config",
            "--no-cache",
            "--quiet",
            "--color",
            "never",
            *INDEX,
        ]
        try:
            with anyio.fail_after(RESOLVE_TIMEOUT.total_seconds()):
                result = await anyio.run_process(
                    command, cwd=folder, env=_environment(), check=False
                )
        except TimeoutError:
            minutes = int(RESOLVE_TIMEOUT.total_seconds() // 60)
            raise UpstreamError(
                f"Resolving {REQUIREMENTS} took longer than {minutes} minutes"
            ) from None
    if result.returncode != 0:
        message = result.stderr.decode(errors="replace").strip()
        raise InvalidRequestError(f"{REQUIREMENTS} cannot be resolved with wheels:\n{message}")
    # The target is part of the lockfile, so of its hash: another target builds anew.
    return f"# Python {PYTHON_VERSION} on {target}\n{result.stdout.decode()}"


def lockfile_hash(lockfile: str) -> str:
    return hashlib.sha256(lockfile.encode()).hexdigest()


def _lines(text: str) -> Iterator[tuple[int, str]]:
    """The logical lines, a backslash at the end joining the next, with the number of the
    first."""
    joined, first = "", None
    for number, line in enumerate(text.splitlines(), start=1):
        first = first or number
        if line.endswith("\\"):
            joined += line[:-1]
            continue
        yield first, joined + line
        joined, first = "", None
    if first is not None:
        yield first, joined


def _environment() -> dict[str, str]:
    environment = {name: os.environ[name] for name in _PASSED_ON if name in os.environ}
    environment["NO_COLOR"] = "1"
    environment["UV_PYTHON_DOWNLOADS"] = "never"
    return environment
