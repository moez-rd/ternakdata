"""Puts the run's code in a folder: a Git checkout, or a published version's files."""

from pathlib import Path

from dbt_runner.spec import Code, GitCode


class CodeError(Exception):
    """The code could not be put in place. The message holds no secret."""


def fetch(code: Code, into: Path) -> str | None:
    """Puts the code in `into`, which must not exist yet. Returns the Git commit it
    holds, for Git code."""
    if isinstance(code, GitCode):
        from dbt_runner.git import checkout

        return checkout(code, into)
    for path, content in code.files.items():
        file = into / path
        file.parent.mkdir(parents=True, exist_ok=True)
        # As published: no newline translation.
        file.write_text(content, encoding="utf-8", newline="")
    return None


def describe(code: Code) -> str:
    """Where the code comes from, for the log."""
    if isinstance(code, GitCode):
        return f"{code.url} at {code.ref}"
    return f"version {code.version} ({len(code.files)} files)"


def project_dir(code_dir: Path, folder_name: str) -> Path:
    """The folder that should hold dbt_project.yml. Raises CodeError if it does not."""
    folder = code_dir / folder_name if folder_name else code_dir
    if not (folder / "dbt_project.yml").is_file():
        where = f"folder {folder_name}" if folder_name else "the code's top folder"
        raise CodeError(f"There is no dbt_project.yml in {where}")
    return folder
