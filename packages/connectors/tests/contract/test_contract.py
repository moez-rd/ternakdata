"""What every connector in the registry must hold to.

Each connector's `tests/<kind>/live.py` starts its example source (`examples/source-<kind>/`),
and these tests run against it. Add a connector to the registry and they run for it.
"""

import importlib.util
from collections.abc import Generator
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

import dlt
import pytest
from pydantic import TypeAdapter

from ternakdata_connectors.base import Connector, Options, Probe, SourceError
from ternakdata_connectors.registry import CONNECTORS, READERS, connector
from ternakdata_connectors.testing import Live

pytestmark = pytest.mark.anyio

ROOT = Path(__file__).parents[4]
TESTS = Path(__file__).parents[1]
# What sample gives of each file, for connectors that read files.
FILE_FIELDS = {"path", "size", "modified_at", "etag"}


@pytest.fixture(scope="module")
def anyio_backend() -> str:
    return "asyncio"


def example_dir(kind: str) -> Path:
    return ROOT / "examples" / f"source-{kind.replace('_', '-')}"


def live_module(kind: str) -> Path:
    return TESTS / kind / "live.py"


def doc(kind: str) -> Path:
    return ROOT / "docs" / "connectors" / f"{kind}.md"


def start(kind: str) -> AbstractContextManager[Live]:
    spec = importlib.util.spec_from_file_location(f"{kind}_live", live_module(kind))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.start()


# Connectors only code reads (custom) have no example to read: only their docs page.
@pytest.fixture(scope="module", params=sorted(READERS))
def kind(request: pytest.FixtureRequest) -> str:
    return request.param


@pytest.fixture(scope="module")
def live(kind: str) -> Generator[Live]:
    with start(kind) as live:
        yield live


# --- What a connector ships with --------------------------------------------------------------


@pytest.mark.parametrize("any_kind", sorted(CONNECTORS))
def test_every_connector_has_its_docs_page(any_kind: str) -> None:
    assert doc(any_kind).is_file(), (
        f"Connector {any_kind} lacks its page `docs/connectors/{any_kind}.md`"
    )


def test_a_connector_only_code_reads_has_no_reader_capabilities() -> None:
    for c in CONNECTORS.values():
        if not c.readable:
            assert not c.capabilities, f"{c.kind}: nothing to check, list or sample"


def test_a_connector_ships_its_example_docs_and_live_source(kind: str) -> None:
    example = example_dir(kind)
    expected = {
        example / "README.md": f"the example source `{example.name}`, with a README.md",
        doc(kind): f"its page `docs/connectors/{kind}.md`",
        live_module(kind): f"`tests/{kind}/live.py`, which starts the example for these tests",
    }
    missing = [what for path, what in expected.items() if not path.is_file()]

    assert not missing, f"Connector {kind} lacks {', '.join(missing)}. See CONTRIBUTING.md"


# --- What the capabilities promise --------------------------------------------------------------


def test_the_probe_has_what_the_capabilities_say(kind: str) -> None:
    c = connector(kind)
    probe = type(c.probe(Options()))

    assert (probe.list_objects is not Probe.list_objects) == ("list_objects" in c.capabilities)
    assert (probe.sample is not Probe.sample) == ("sample" in c.capabilities)


def test_items_have_what_the_capabilities_say(kind: str) -> None:
    c = connector(kind)
    item = c.reader.item_model().model_json_schema()
    properties = item["properties"]

    assert "name" in properties
    # Files are copied as they are: no write mode.
    assert ("mode" in properties) == (c.reads == "rows")
    if c.reads == "rows":
        modes = TypeAdapter[Any](c.reader.item_model().model_fields["mode"].annotation)
        assert modes.json_schema()["enum"].count("merge") == ("merge" in c.capabilities)
    assert ("cursor" in properties) == ("incremental" in c.capabilities)


def test_the_scope_is_a_field_of_the_source(kind: str) -> None:
    source = connector(kind).reader

    assert source.items_field in source.model_fields
    if source.scope_field is not None:
        assert "list_objects" in connector(kind).capabilities
        assert source.scope_field in source.model_fields


# --- What it does against its example -----------------------------------------------------------


def test_settings_and_source_round_trip(kind: str, live: Live) -> None:
    c = connector(kind)
    settings = c.settings.model_validate(live.settings)
    source = c.reader.model_validate(live.source)

    assert c.settings.model_validate_json(settings.model_dump_json()) == settings
    assert c.reader.model_validate_json(source.model_dump_json()) == source
    assert settings.needs_secret() == (live.secret is not None)
    assert live.item in source.table_names
    assert settings.address()
    for text in (settings.address(), settings.model_dump_json()):
        assert not live.secret or live.secret not in text


async def test_check_refuses_a_wrong_secret_without_repeating_it(kind: str, live: Live) -> None:
    c = connector(kind)
    settings = c.settings.model_validate(live.settings)
    probe = c.probe(live.options)

    await probe.check(settings, live.secret)
    with pytest.raises(SourceError) as error:
        await probe.check(settings, live.wrong_secret)

    assert error.value.args and str(error.value)
    for secret in (live.secret, live.wrong_secret):
        assert not secret or secret not in str(error.value)


async def test_list_objects_finds_the_table(kind: str, live: Live) -> None:
    c = connector(kind)
    if "list_objects" not in c.capabilities:
        pytest.skip(f"{kind} does not list objects")
    settings = c.settings.model_validate(live.settings)
    source = c.reader.model_validate(live.source)
    scope = None
    if c.reader.scope_field is not None:
        scope = c.reader.scope(getattr(source, c.reader.scope_field))

    objects = await c.probe(live.options).list_objects(settings, live.secret, scope)

    found = {o.name: o for o in objects}
    assert (live.listed or live.item) in found
    if c.reads == "rows":
        assert found[live.item].columns


async def test_sample_reads_the_first_page(kind: str, live: Live) -> None:
    c = connector(kind)
    if "sample" not in c.capabilities:
        pytest.skip(f"{kind} does not sample")
    settings = c.settings.model_validate(live.settings)
    source = c.reader.model_validate(live.source)
    item = getattr(source, c.reader.items_field)[0]

    sample = await c.probe(live.options).sample(settings, live.secret, item, None)

    assert sample.rows and sample.row_count > 0
    assert not live.secret or live.secret not in sample.url
    if c.reads == "files":
        assert all(FILE_FIELDS <= row.keys() for row in sample.rows)


def test_read_loads_the_table(
    kind: str, live: Live, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    c: Connector[Any, Any] = connector(kind)
    settings = c.settings.model_validate(live.settings)
    source = c.reader.model_validate(live.source)
    monkeypatch.setenv("RUNTIME__DLTHUB_TELEMETRY", "false")

    pipeline = dlt.pipeline(
        pipeline_name=f"contract_{kind}",
        destination=dlt.destinations.filesystem(bucket_url=(tmp_path / "data").as_uri()),
        dataset_name="contract",
        pipelines_dir=str(tmp_path / "pipelines"),
    )

    info = pipeline.run(
        c.read_source(settings, live.secret, source, live.options), loader_file_format="parquet"
    )

    info.raise_on_failed_jobs()
    trace = pipeline.last_trace
    assert trace is not None and trace.last_normalize_info is not None
    # For files: a row per file, as dlt's file items describe them.
    assert trace.last_normalize_info.row_counts.get(live.item, 0) > 0


def test_read_gives_the_files_bytes(kind: str, live: Live) -> None:
    c: Connector[Any, Any] = connector(kind)
    if c.reads != "files":
        pytest.skip(f"{kind} reads rows")
    settings = c.settings.model_validate(live.settings)
    source = c.reader.model_validate(live.source)

    resource = c.read_source(settings, live.secret, source, live.options).resources[live.item]
    files = list(resource)

    assert files
    assert all(file["relative_path"] and file["size_in_bytes"] >= 0 for file in files)
    # What a run compares with the copy, to copy only new and changed files.
    assert all(file["etag"] for file in files)
    assert len(files[0].read_bytes()) == files[0]["size_in_bytes"]
