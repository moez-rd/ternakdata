import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import ternakdata
from pydantic import ValidationError
from python_runner import context
from python_runner.context import CONTEXT_VARIABLE, NotInARun, Run, current, session_conf
from python_runner.local_spark import NO_DEFAULT, SETTINGS
from python_runner.spec import RunContext, RunSpec


def run_of(spec: dict[str, Any]) -> Run:
    parsed = RunSpec.model_validate(spec)
    return Run(context_of(parsed))


def context_of(spec: RunSpec) -> RunContext:
    return RunContext(auth=spec.auth, spark=spec.spark, parameters=spec.parameters)


def test_parameters_are_typed_and_read_only(spec: dict[str, Any]) -> None:
    parameters = run_of(spec).parameters

    assert dict(parameters) == {
        "day": date(2026, 12, 19),
        "limit": 7,
        "ratio": 0.5,
        "dry_run": False,
        "label": "nightly",
    }
    with pytest.raises(TypeError):
        parameters["day"] = date(2027, 1, 1)  # ty: ignore[invalid-assignment]


def test_the_run_token_is_only_for_the_catalogs_the_run_was_given(spec: dict[str, Any]) -> None:
    run = run_of(spec)
    try:
        assert run.token("lab").value == spec["auth"]["token"]
        assert run.token("raw") is run.token("lab")
        with pytest.raises(PermissionError, match="The run has no catalog prod"):
            run.token("prod")
    finally:
        run.close()


def test_the_session_has_every_catalog_and_the_default_namespace(spec: dict[str, Any]) -> None:
    parsed = RunSpec.model_validate(spec)

    conf = session_conf(context_of(parsed), "token-now")

    assert conf["spark.sql.defaultCatalog"] == "lab"
    assert conf["spark.sql.catalog.lab.default-namespace"] == "analytics"
    assert "spark.sql.catalog.raw.default-namespace" not in conf
    for catalog in ("lab", "raw"):
        # The token of the moment Spark starts, not the spec's.
        assert conf[f"spark.sql.catalog.{catalog}.token"] == "token-now"
        exchange = conf[f"spark.sql.catalog.{catalog}.oauth2-server-uri"]
        assert exchange == spec["auth"]["exchange_url"]
        # Lakekeeper purges a dropped table: Spark could no longer read it to find its files.
        assert conf[f"spark.sql.catalog.{catalog}.rest-catalog-purge"] == "true"
    assert conf["spark.ternakdata.volume-signer.uri"] == spec["spark"]["volume_signer_uri"]


def test_without_a_default_the_session_names_none(spec: dict[str, Any]) -> None:
    del spec["spark"]["default_catalog"], spec["spark"]["default_namespace"]

    conf = session_conf(context_of(RunSpec.model_validate(spec)), "token-now")

    assert "spark.sql.defaultCatalog" not in conf
    assert not [key for key in conf if key.endswith(".default-namespace")]
    assert conf["spark.sql.catalog.raw.token"] == "token-now"


def test_a_run_may_have_no_catalog(spec: dict[str, Any]) -> None:
    spec["spark"] = {"catalogs": [], "volume_signer_uri": spec["spark"]["volume_signer_uri"]}

    conf = session_conf(context_of(RunSpec.model_validate(spec)), "token-now")

    assert not [key for key in conf if key.startswith("spark.sql.catalog.")]
    with pytest.raises(PermissionError, match="The run has no catalog lab"):
        run_of(spec).token("lab")


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"default_catalog": None}, "go together"),
        ({"default_namespace": None}, "go together"),
        ({"default_catalog": "other"}, "default_catalog other is not in catalogs"),
    ],
)
def test_a_default_is_a_catalog_of_the_run_and_a_namespace(
    spec: dict[str, Any], change: dict[str, Any], reason: str
) -> None:
    spec["spark"] |= change

    with pytest.raises(ValidationError, match=reason):
        RunSpec.model_validate(spec)


def test_every_session_has_a_default_catalog_that_refuses_tables() -> None:
    assert SETTINGS["spark.sql.defaultCatalog"] == NO_DEFAULT
    for catalog in (NO_DEFAULT, "spark_catalog"):
        assert SETTINGS[f"spark.sql.catalog.{catalog}"] == "ternakdata.catalog.NoTables"


def test_a_renewed_token_goes_to_spark_for_every_catalog(spec: dict[str, Any]) -> None:
    run = run_of(spec)
    # Before Spark starts there is nothing to hand the token to.
    run._renewed("early")
    settings: dict[str, str] = {}
    run._session = SimpleNamespace(  # ty: ignore[invalid-assignment]
        conf=SimpleNamespace(set=settings.__setitem__)
    )

    run._renewed("token-now")

    assert settings == {
        "spark.sql.catalog.lab.token": "token-now",
        "spark.sql.catalog.raw.token": "token-now",
    }


def test_outside_a_run_ternakdata_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(CONTEXT_VARIABLE, raising=False)
    monkeypatch.setattr(context, "_run", None)

    with pytest.raises(NotInARun, match="works in a run of a Python file or a notebook only"):
        ternakdata.parameters  # noqa: B018


def test_the_run_is_read_from_its_context_file(
    spec: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from python_runner.main import context_json

    file = tmp_path / "context.json"
    file.write_text(context_json(RunSpec.model_validate(spec)), encoding="utf-8")
    monkeypatch.setenv(CONTEXT_VARIABLE, str(file))
    monkeypatch.setattr(context, "_run", None)

    assert ternakdata.parameters["label"] == "nightly"
    assert current() is current()
    data = json.loads(file.read_text(encoding="utf-8"))
    assert data["auth"]["token"] == spec["auth"]["token"]
    with pytest.raises(AttributeError):
        ternakdata.nope  # noqa: B018
