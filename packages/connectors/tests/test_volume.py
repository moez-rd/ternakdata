import pytest
from pydantic import ValidationError

from ternakdata_connectors.volume import VolumeSource, VolumeTable


def test_a_set_of_files_has_defaults_for_all_but_its_table() -> None:
    table = VolumeTable.model_validate({"name": "orders"})

    assert (table.path, table.glob, table.format, table.mode) == ("", "**", "csv", "append")
    assert table.key_prefix == ""


@pytest.mark.parametrize(("path", "kept"), [("/orders/2026/", "orders/2026"), ("", ""), ("a", "a")])
def test_the_folder_is_kept_without_slashes(path: str, kept: str) -> None:
    table = VolumeTable.model_validate({"name": "orders", "path": path})

    assert table.path == kept
    assert table.key_prefix == (f"{kept}/" if kept else "")


@pytest.mark.parametrize(
    ("glob", "path", "matches"),
    [
        ("**", "2026/12/a.csv", True),
        ("*.csv", "a.csv", True),
        ("*.csv", "2026/a.csv", False),
        ("**/*.csv", "2026/a.csv", True),
        ("**/*.csv", "a.json", False),
    ],
)
def test_the_glob_picks_files_below_the_folder(glob: str, path: str, matches: bool) -> None:
    assert VolumeTable.model_validate({"name": "t", "glob": glob}).matches(path) is matches


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"path": "a/../b"}, "'.' or '..'"),
        ({"glob": "/etc/*"}, "relative to its folder"),
        ({"format": "xlsx"}, "format"),
        ({"mode": "merge"}, "merge needs a primary_key"),
        ({"name": "2026"}, "name"),
    ],
)
def test_a_bad_set_of_files_is_refused(change: dict[str, str], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        VolumeTable.model_validate({"name": "orders"} | change)


def test_each_table_is_listed_once() -> None:
    with pytest.raises(ValidationError, match="each table may be listed once"):
        VolumeSource.model_validate({"tables": [{"name": "a"}, {"name": "a", "path": "b"}]})
