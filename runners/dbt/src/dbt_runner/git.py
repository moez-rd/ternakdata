"""Checks the dbt project out of its Git repository."""

import base64
import os
import subprocess
from pathlib import Path

from dbt_runner.code import CodeError
from dbt_runner.spec import GitCode

# Seconds a clone may take.
CLONE_TIMEOUT = 300


class GitError(CodeError):
    """The repository could not be checked out. The message is git's own, without secrets."""


def checkout(source: GitCode, into: Path) -> str:
    """Clones `source.ref` of the repository into `into`, which must not exist yet, and
    returns the commit it holds."""
    env = os.environ | {
        # Never wait for a password on a terminal nobody watches.
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "",
    }
    if source.token is not None:
        # In the environment, not on the command line, where other users of the machine
        # could read it. Sent with every request of this clone only.
        user = source.username or "x-access-token"
        pair = f"{user}:{source.token.get_secret_value()}".encode()
        env |= {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.extraHeader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {base64.b64encode(pair).decode()}",
        }
    _git(
        ["clone", "--depth", "1", "--single-branch", "--branch", source.ref, "--", source.url],
        str(into),
        env=env,
    )
    return _git(["-C", str(into), "rev-parse", "HEAD"], env=env).strip()


def _git(args: list[str], *more: str, env: dict[str, str]) -> str:
    try:
        done = subprocess.run(
            ["git", *args, *more],
            env=env,
            capture_output=True,
            text=True,
            timeout=CLONE_TIMEOUT,
            check=False,
        )
    except FileNotFoundError:
        raise GitError("git is not installed where the runner runs") from None
    except subprocess.TimeoutExpired:
        raise GitError(f"git took longer than {CLONE_TIMEOUT} seconds") from None
    if done.returncode != 0:
        lines = [line for line in done.stderr.strip().splitlines() if line.strip()]
        raise GitError(lines[-1] if lines else f"git failed with exit code {done.returncode}")
    return done.stdout
