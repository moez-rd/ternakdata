"""requirements.txt: what is accepted, and what is refused before it reaches the resolver."""

from pathlib import Path

import pytest

from control_plane.environments.requirements import PYTHON_VERSION, parse, target_platform
from control_plane.errors import InvalidRequestError


def test_plain_requirements_are_normalized() -> None:
    text = (
        "# packages\n"
        "Pandas >= 2.2  # dataframes\n"
        "\n"
        "requests[socks]==2.32.3 ; python_version >= '3.12'\n"
        "pyarrow\\\n"
        "==18.0\n"
    )

    assert parse(text) == [
        "Pandas>=2.2",
        'requests[socks]==2.32.3; python_version >= "3.12"',
        "pyarrow==18.0",
    ]


def test_no_package_is_nothing() -> None:
    assert parse("# none yet\n\n") == []


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("-r other.txt", "options such as -r are not allowed"),
        ("--index-url https://example.com/simple", "options such as --index-url"),
        ("-e .", "options such as -e"),
        ("shop @ https://example.com/shop.whl", "packages from a URL are not allowed"),
        ("pandas==${INTERNAL_TOKEN}", "variables are not allowed"),
        ("./shop", "is not a package requirement"),
        ("pandas >>> 2", "is not a package requirement"),
    ],
)
def test_what_is_not_a_plain_requirement_is_refused(line: str, message: str) -> None:
    with pytest.raises(InvalidRequestError, match=message) as refused:
        parse(f"pandas\n{line}\n")

    assert str(refused.value).startswith("requirements.txt, line 2")


def test_runs_get_linux_wheels() -> None:
    assert target_platform() in ("x86_64-manylinux_2_40", "aarch64-manylinux_2_40")


def test_packages_are_resolved_for_the_runner_images_python() -> None:
    dockerfile = Path(__file__).parents[3] / "runners" / "Dockerfile"

    runner = dockerfile.read_text().split("AS runner\n")[0].rsplit("FROM ", 1)[1]

    assert runner.startswith(f"python:{PYTHON_VERSION}-")
