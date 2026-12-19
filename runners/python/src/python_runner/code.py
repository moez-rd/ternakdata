"""Puts the run's code in a folder: a Git checkout, or a published version's files."""

from pathlib import Path

from python_runner.spec import Code, GitCode


class CodeError(Exception):
    """The code could not be put in place. The message holds no secret."""


def fetch(code: Code, into: Path) -> str | None:
    """Puts the code in `into`, which must not exist yet. Returns the Git commit it
    holds, for Git code."""
    if isinstance(code, GitCode):
        from python_runner.git import checkout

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


def main_file(code_dir: Path, main: str) -> Path:
    """The file the run runs. Raises CodeError if the code has none there."""
    file = code_dir / main
    if not file.is_file():
        raise CodeError(f"There is no {main} in the code")
    return file
