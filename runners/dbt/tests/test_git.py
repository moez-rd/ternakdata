import subprocess
from pathlib import Path

import pytest

from dbt_runner.git import GitError, checkout, project_dir
from dbt_runner.spec import GitSource


def git(*args: str, cwd: Path) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    """A repository with a dbt project in folder dbt, on branch main and tag v1."""
    repo = tmp_path / "origin"
    (repo / "dbt").mkdir(parents=True)
    (repo / "dbt" / "dbt_project.yml").write_text("name: shop\n", encoding="utf-8")
    git("init", "--quiet", "--initial-branch", "main", cwd=repo)
    git("add", ".", cwd=repo)
    git("commit", "--quiet", "-m", "first", cwd=repo)
    git("tag", "v1", cwd=repo)
    return repo


def test_checkout_returns_the_commit(repository: Path, tmp_path: Path) -> None:
    head = git("rev-parse", "HEAD", cwd=repository)
    source = GitSource(url=repository.as_uri(), ref="main", subdirectory="dbt")

    commit = checkout(source, tmp_path / "checkout")

    assert commit == head
    assert project_dir(tmp_path / "checkout", "dbt") == tmp_path / "checkout" / "dbt"


def test_checkout_of_a_tag(repository: Path, tmp_path: Path) -> None:
    source = GitSource(url=repository.as_uri(), ref="v1")

    assert checkout(source, tmp_path / "checkout") == git("rev-parse", "v1", cwd=repository)


def test_a_missing_branch_says_so(repository: Path, tmp_path: Path) -> None:
    source = GitSource(url=repository.as_uri(), ref="nope")

    with pytest.raises(GitError, match="nope"):
        checkout(source, tmp_path / "checkout")


def test_a_missing_repository_says_so(tmp_path: Path) -> None:
    source = GitSource(url=(tmp_path / "missing").as_uri())

    with pytest.raises(GitError):
        checkout(source, tmp_path / "checkout")


def test_a_folder_without_a_project_says_where(repository: Path, tmp_path: Path) -> None:
    checkout(GitSource(url=repository.as_uri()), tmp_path / "checkout")

    with pytest.raises(GitError, match="the repository's root"):
        project_dir(tmp_path / "checkout", "")
    with pytest.raises(GitError, match="folder models"):
        project_dir(tmp_path / "checkout", "models")
