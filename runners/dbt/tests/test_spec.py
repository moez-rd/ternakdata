from typing import Any

import pytest
from pydantic import ValidationError

from dbt_runner.spec import GitCode, RunSpec, WorkspaceCode


def test_a_complete_spec_is_valid(spec: dict[str, Any]) -> None:
    run = RunSpec.model_validate(spec)

    assert run.command == "build"
    assert run.project_dir == "dbt"
    # Secrets do not show when the spec is printed or logged.
    assert spec["code"]["token"] not in repr(run)
    for catalog in spec["spark"]["catalogs"]:
        assert catalog["auth"]["token"] not in repr(run)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("", ""),
        ("/", ""),
        ("dbt/", "dbt"),
        ("/a/b/", "a/b"),
        ("examples/dbt-shop", "examples/dbt-shop"),
    ],
)
def test_project_dirs_are_normalized(spec: dict[str, Any], value: str, expected: str) -> None:
    assert RunSpec.model_validate(spec | {"project_dir": value}).project_dir == expected


@pytest.mark.parametrize("value", ["..", "a/../b", "./a", "a//b", r"a\b"])
def test_project_dirs_stay_in_the_code(spec: dict[str, Any], value: str) -> None:
    with pytest.raises(ValidationError, match="plain relative path"):
        RunSpec.model_validate(spec | {"project_dir": value})


@pytest.mark.parametrize(
    "url", ["ssh://git@example.com/a.git", "git@example.com:a.git", "ext::sh -c id", "https://"]
)
def test_only_http_and_file_urls_are_allowed(url: str) -> None:
    with pytest.raises(ValidationError, match="url"):
        GitCode(kind="git", url=url)


@pytest.mark.parametrize("ref", ["--upload-pack=x", "-b", "main branch", ""])
def test_refs_cannot_be_options(ref: str) -> None:
    with pytest.raises(ValidationError, match="ref"):
        GitCode(kind="git", url="https://git.example.com/a.git", ref=ref)


def test_the_default_catalog_must_be_listed(spec: dict[str, Any]) -> None:
    spec["spark"]["default_catalog"] = "other"

    with pytest.raises(ValidationError, match="not in catalogs"):
        RunSpec.model_validate(spec)


def test_a_catalog_is_listed_once(spec: dict[str, Any]) -> None:
    spec["spark"]["catalogs"].append(spec["spark"]["catalogs"][0])

    with pytest.raises(ValidationError, match="once"):
        RunSpec.model_validate(spec)


def test_unknown_commands_are_refused(spec: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="command"):
        RunSpec.model_validate(spec | {"command": "run-operation"})


def test_unknown_fields_are_refused(spec: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="extra"):
        RunSpec.model_validate(spec | {"extra": "x"})


def test_dbt_args_carry_the_selection(spec: dict[str, Any]) -> None:
    run = RunSpec.model_validate(
        spec
        | {
            "command": "run",
            "select": ["+fct_sales", "tag:nightly"],
            "exclude": ["path:models/staging"],
            "full_refresh": True,
        }
    )

    assert run.dbt_args() == [
        "run",
        "--select",
        "+fct_sales tag:nightly",
        "--exclude",
        "path:models/staging",
        "--full-refresh",
    ]
    assert RunSpec.model_validate(spec).dbt_args() == ["build"]


@pytest.mark.parametrize(
    "change",
    [
        {"select": ["--vars"]},
        {"select": ["a b"]},
        {"exclude": [""]},
        {"command": "test", "full_refresh": True},
    ],
)
def test_bad_selections_are_refused(spec: dict[str, Any], change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        RunSpec.model_validate(spec | change)


def test_workspace_code_is_a_published_version(spec: dict[str, Any]) -> None:
    spec["code"] = {"kind": "workspace", "version": 2, "files": {"dbt/dbt_project.yml": "x"}}

    code = RunSpec.model_validate(spec).code

    assert isinstance(code, WorkspaceCode)
    assert (code.version, list(code.files)) == (2, ["dbt/dbt_project.yml"])


@pytest.mark.parametrize(
    "path", ["", "/a.sql", "a/", "../a.sql", "a/./b.sql", "a//b.sql", r"a\b.sql"]
)
def test_workspace_files_stay_in_the_code(path: str) -> None:
    with pytest.raises(ValidationError, match="plain relative"):
        WorkspaceCode(kind="workspace", version=1, files={path: ""})


def test_workspace_code_has_files() -> None:
    with pytest.raises(ValidationError, match="files"):
        WorkspaceCode(kind="workspace", version=1, files={})
