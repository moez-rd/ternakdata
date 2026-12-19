from pathlib import Path

import pytest

from dbt_runner.code import CodeError, fetch, project_dir
from dbt_runner.spec import WorkspaceCode

FILES = {
    "dbt_project.yml": "name: shop\r\nprofile: x\n",
    "models/staging/stg_orders.sql": "select 1 -- caf\u00e9\n",
}


def test_a_version_s_files_are_written_as_published(tmp_path: Path) -> None:
    code = WorkspaceCode(kind="workspace", version=3, files=FILES)

    commit = fetch(code, tmp_path / "code")

    assert commit is None
    written = {
        path.relative_to(tmp_path / "code").as_posix(): path.read_bytes().decode()
        for path in (tmp_path / "code").rglob("*")
        if path.is_file()
    }
    assert written == FILES
    assert project_dir(tmp_path / "code", "") == tmp_path / "code"


def test_a_folder_without_a_project_says_where(tmp_path: Path) -> None:
    fetch(WorkspaceCode(kind="workspace", version=1, files={"models/a.sql": ""}), tmp_path / "c")

    with pytest.raises(CodeError, match="the code's top folder"):
        project_dir(tmp_path / "c", "")
    with pytest.raises(CodeError, match="folder models"):
        project_dir(tmp_path / "c", "models")
