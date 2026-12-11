import subprocess
import sys
from dataclasses import replace
from typing import Any

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from ternakdata_connectors.base import Options, Probe
from ternakdata_connectors.registry import CONNECTORS, connector, probes, variants


def test_every_connector_is_listed_by_its_kind() -> None:
    assert all(kind == c.kind for kind, c in CONNECTORS.items())
    assert connector("rest_api").name == "RestApi"
    with pytest.raises(KeyError, match="mysql"):
        connector("mysql")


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


# --- What every connector must hold to -----------------------------------------------------


@pytest.mark.parametrize("kind", CONNECTORS)
def test_the_probe_has_what_the_capabilities_say(kind: str) -> None:
    c = connector(kind)
    probe = type(c.probe(Options()))

    assert (probe.list_objects is not Probe.list_objects) == ("list_objects" in c.capabilities)
    assert (probe.sample is not Probe.sample) == ("sample" in c.capabilities)


@pytest.mark.parametrize("kind", CONNECTORS)
def test_items_have_what_the_capabilities_say(kind: str) -> None:
    c = connector(kind)
    item = c.source.item_model().model_json_schema()
    properties = item["properties"]

    assert "name" in properties
    modes = TypeAdapter[Any](c.source.item_model().model_fields["mode"].annotation)
    assert modes.json_schema()["enum"].count("merge") == ("merge" in c.capabilities)
    assert ("cursor" in properties) == ("incremental" in c.capabilities)


@pytest.mark.parametrize("kind", CONNECTORS)
def test_the_scope_is_a_field_of_the_source(kind: str) -> None:
    source = connector(kind).source

    assert source.items_field in source.model_fields
    if source.scope_field is not None:
        assert "list_objects" in connector(kind).capabilities
        assert source.scope_field in source.model_fields


def test_a_scope_is_checked_as_its_field() -> None:
    source = connector("postgres").source

    assert source.scope(None) == "public"
    assert source.scope("sales") == "sales"
    with pytest.raises(ValidationError):
        source.scope("x; drop")
    assert connector("rest_api").source.scope("anything") is None


def test_a_connector_must_check() -> None:
    with pytest.raises(ValueError, match="check"):
        replace(connector("postgres"), capabilities=frozenset({"merge"}))
