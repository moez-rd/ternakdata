import subprocess
import sys
from dataclasses import replace
from typing import Any

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from ternakdata_connectors.base import Options, UnsupportedError
from ternakdata_connectors.python import PythonSource
from ternakdata_connectors.registry import CONNECTORS, READERS, connector, probes, variants


def test_every_connector_is_listed_by_its_kind() -> None:
    assert all(kind == c.kind for kind, c in CONNECTORS.items())
    assert connector("rest_api").name == "RestApi"
    with pytest.raises(KeyError, match="oracle"):
        connector("oracle")


def test_the_registry_loads_neither_dlt_nor_probe_dependencies() -> None:
    # In a fresh interpreter: the control plane has no dlt, the runner no asyncpg or httpx.
    code = (
        "import sys; import ternakdata_connectors.registry; "
        "print(sorted(m for m in ('dlt', 'asyncpg', 'httpx') if m in sys.modules))"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)

    assert done.stdout.strip() == "[]"


def test_probes_are_built_per_kind() -> None:
    assert set(probes(Options())) == set(CONNECTORS)


class Envelope(BaseModel):
    kind: str


def test_variants_are_told_apart_by_kind() -> None:
    union = TypeAdapter[Any](
        variants(lambda c: Envelope, "Envelope", lambda c: {"settings": (c.settings, ...)})
    )

    parsed = union.validate_python(
        {"kind": "postgres", "settings": {"host": "db", "database": "d", "user": "u"}}
    )

    assert type(parsed).__name__ == "PostgresEnvelope"
    assert isinstance(parsed, Envelope)
    with pytest.raises(ValidationError, match="base_url"):
        union.validate_python({"kind": "rest_api", "settings": {"host": "db"}})


def test_a_scope_is_checked_as_its_field() -> None:
    source = connector("postgres").reader

    assert source.scope(None) == "public"
    assert source.scope("sales") == "sales"
    with pytest.raises(ValidationError):
        source.scope("x; drop")
    assert connector("rest_api").reader.scope("anything") is None


def test_a_connector_must_check() -> None:
    with pytest.raises(ValueError, match="check"):
        replace(connector("postgres"), capabilities=frozenset({"merge"}))


def test_a_source_asks_only_what_its_connector_can() -> None:
    postgres = connector("postgres")
    source = postgres.reader.model_validate(
        {
            "tables": [
                {"name": "orders", "mode": "append", "cursor": "updated_at"},
                {"name": "customers", "mode": "merge", "primary_key": ["id"], "cursor": "at"},
            ]
        }
    )
    plain = replace(postgres, capabilities=frozenset({"check", "list_objects"}))
    no_merge = replace(postgres, capabilities=frozenset({"check", "incremental"}))

    assert postgres.lacking(source) is None
    assert "orders" in (plain.lacking(source) or "")
    assert "customers" in (no_merge.lacking(source) or "")


def test_a_custom_connection_is_read_only_by_code() -> None:
    custom = connector("custom")
    settings = custom.settings.model_validate(
        {"values": [{"name": "base_url", "value": "https://api.example.com"}], "has_secret": False}
    )

    assert "custom" not in READERS
    assert not custom.readable
    assert settings.as_dict() == {"base_url": "https://api.example.com"}
    assert not settings.needs_secret()
    with pytest.raises(UnsupportedError, match="only by code"):
        _ = custom.reader
    with pytest.raises(ValidationError, match="name of its own"):
        custom.settings.model_validate({"values": [{"name": "a", "value": "1"}] * 2})


def test_a_python_source_names_a_py_file() -> None:
    source = PythonSource.model_validate({"folder": "ingest/shop", "main": "orders.py"})

    assert source.table_names == []
    assert source.function == "source"
    for main in ("orders.txt", "/orders.py", "../orders.py", "a//b.py"):
        with pytest.raises(ValidationError):
            PythonSource.model_validate({"main": main})
