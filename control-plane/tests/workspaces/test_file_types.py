import json

import pytest

from control_plane.workspaces.blobs import git_hash
from control_plane.workspaces.file_types import UnknownFileTypeError, file_type
from control_plane.workspaces.file_types.text import InvalidFileContentError


def notebook(**changes: object) -> dict:
    cell = {
        "cell_type": "code",
        "id": "c1",
        "metadata": {},
        "source": "spark.sql('select 1')",
        "outputs": [{"output_type": "stream", "name": "stdout", "text": "big output"}],
        "execution_count": 7,
    }
    return {"cells": [cell], "metadata": {}, "nbformat": 4, "nbformat_minor": 5, **changes}


def test_git_hash_is_gits_blob_hash() -> None:
    # `printf 'hello\n' | git hash-object --stdin`
    assert git_hash(b"hello\n") == "ce013625030ba8dba906f756967f9e9ca394464a"


@pytest.mark.parametrize(
    ("path", "extension"),
    [
        ("q.sql", ".sql"),
        ("a/b/job.py", ".py"),
        ("n.ipynb", ".ipynb"),
        ("requirements.txt", ".txt"),
        ("dbt_project.yml", ".yml"),
    ],
)
def test_the_type_follows_the_extension(path: str, extension: str) -> None:
    assert file_type(path).extension == extension


@pytest.mark.parametrize(
    "path", ["a.md", "Q.SQL", "Makefile", ".env", "a.sql/b", "x.py.bak", "profiles.yaml"]
)
def test_unknown_extensions_are_refused(path: str) -> None:
    with pytest.raises(UnknownFileTypeError):
        file_type(path)


def test_text_must_be_utf8() -> None:
    assert file_type("a.sql").normalize("select 'é'".encode()) == "select 'é'".encode()
    with pytest.raises(InvalidFileContentError, match="UTF-8"):
        file_type("a.sql").normalize(b"\xff\xfe")


def test_a_notebook_is_saved_without_its_outputs() -> None:
    saved = json.loads(file_type("n.ipynb").normalize(json.dumps(notebook()).encode()))

    [cell] = saved["cells"]
    assert (cell["outputs"], cell["execution_count"]) == ([], None)
    assert "".join(cell["source"]) == "spark.sql('select 1')"


@pytest.mark.parametrize("content", [b"", b"  \n"])
def test_an_empty_notebook_is_a_new_one(content: bytes) -> None:
    saved = json.loads(file_type("n.ipynb").normalize(content))

    assert saved["nbformat"] == 4
    [cell] = saved["cells"]
    assert (cell["cell_type"], "".join(cell["source"])) == ("code", "")
    assert cell["id"]


def test_a_notebook_without_cell_ids_gets_them() -> None:
    old = notebook(nbformat_minor=4)
    del old["cells"][0]["id"]

    saved = json.loads(file_type("n.ipynb").normalize(json.dumps(old).encode()))

    assert saved["nbformat_minor"] == 5
    assert saved["cells"][0]["id"]


@pytest.mark.parametrize(
    "content",
    [
        b"not json",
        b"[]",
        json.dumps(notebook(nbformat=3)).encode(),
        json.dumps({"cells": [], "nbformat": 4, "nbformat_minor": 5}).encode(),
        json.dumps(notebook(cells=[{"cell_type": "weird", "id": "x", "source": ""}])).encode(),
    ],
)
def test_an_invalid_notebook_is_refused(content: bytes) -> None:
    with pytest.raises(InvalidFileContentError):
        file_type("n.ipynb").normalize(content)
