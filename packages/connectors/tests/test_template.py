"""The connector template stays importable and valid, so that a copy starts from working code."""

import importlib
from typing import Any

import pytest
from pydantic import ValidationError

from ternakdata_connectors._template import EXAMPLE
from ternakdata_connectors.registry import CONNECTORS


def test_the_template_is_not_registered() -> None:
    assert EXAMPLE.kind not in CONNECTORS


def test_the_template_holds_to_its_capabilities() -> None:
    item = EXAMPLE.source.item_model().model_json_schema()["properties"]

    assert EXAMPLE.capabilities == {"check"}
    assert {"name", "mode"} <= set(item)
    assert "merge" not in item["mode"]["enum"]
    assert "cursor" not in item


def test_the_template_models_check_their_input() -> None:
    settings = EXAMPLE.settings.model_validate({"host": "db", "user": "reader"})
    table: dict[str, Any] = {"name": "orders", "mode": "replace"}

    assert settings.address() == "db:1234"
    assert EXAMPLE.source.model_validate({"tables": [table]}).table_names == ["orders"]
    with pytest.raises(ValidationError, match="once"):
        EXAMPLE.source.model_validate({"tables": [table, table]})


def test_the_template_files_import() -> None:
    for module in ("probe", "read"):
        importlib.import_module(f"ternakdata_connectors._template.{module}")
