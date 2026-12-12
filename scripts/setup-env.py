#!/usr/bin/env python3
"""Creates .env files from .env.example. Safe to run repeatedly.

    bun run setup-env              create or complete the .env files
    bun run setup-env --check      only check, change nothing
    bun run setup-env -f|--force   recreate every .env from .env.example,
                                   overwriting existing values and secrets

Rules:
- A missing .env is copied from .env.example.
- Keys in .env.example that are missing from .env are added.
- A secret gets a random value only while it is empty or equal to the
  placeholder in .env.example. Existing values are never overwritten,
  except with --force.
- Derived values (for example DATABASE_URL) always follow the root .env.
- Secret values are never printed.
"""

from __future__ import annotations

import re
import secrets
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote as url_quote

ROOT = Path(__file__).resolve().parent.parent

LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
SAFE_UNQUOTED = re.compile(r"^[A-Za-z0-9_\-.:/@+%=,]*$")

type Values = dict[str, str]


@dataclass(frozen=True)
class Target:
    example: str
    env: str
    secrets: tuple[str, ...] = ()
    derive: Callable[[Values], dict[str, str]] | None = field(default=None)


# These defaults must match the `${VAR:-...}` defaults in compose.yaml.
def _get(values: Values, key: str, fallback: str) -> str:
    return values.get(key) or fallback


def _derive_control_plane(root: Values) -> dict[str, str]:
    # The `ternakdata` role is created by deploy/compose/postgres/01-create-databases.sh.
    password = url_quote(_get(root, "CONTROL_PLANE_DB_PASSWORD", ""), safe="")
    pg_port = _get(root, "POSTGRES_PORT", "5432")
    lk_port = _get(root, "LAKEKEEPER_PORT", "8181")
    s3_port = _get(root, "RUSTFS_PORT", "9000")
    spark_port = _get(root, "SPARK_CONNECT_PORT", "15002")
    # 127.0.0.1, not localhost: compose binds IPv4 only, and on Windows `localhost`
    # tries IPv6 (::1) first, which costs about 2 seconds per new database connection.
    return {
        "DATABASE_URL": f"postgresql+asyncpg://ternakdata:{password}@127.0.0.1:{pg_port}/ternakdata",
        "LAKEKEEPER_URL": f"http://127.0.0.1:{lk_port}",
        # RustFS root credentials for now; a dedicated RustFS user comes later.
        "S3_ENDPOINT": f"http://127.0.0.1:{s3_port}",
        "S3_ACCESS_KEY": _get(root, "RUSTFS_ACCESS_KEY", ""),
        "S3_SECRET_KEY": _get(root, "RUSTFS_SECRET_KEY", ""),
        "SPARK_CONNECT_URL": f"sc://127.0.0.1:{spark_port}",
        "SECRETS_ENCRYPTION_KEY": _get(root, "SECRETS_ENCRYPTION_KEY", ""),
        # The tokens' `iss`: the same as the one Lakekeeper trusts (compose.yaml).
        "ISSUER_URL": _get(root, "ISSUER_URL", "http://control-plane:8000"),
        "INTERNAL_TOKEN": _get(root, "INTERNAL_TOKEN", ""),
    }


def _derive_orchestrator(root: Values) -> dict[str, str]:
    password = url_quote(_get(root, "CONTROL_PLANE_DB_PASSWORD", ""), safe="")
    pg_port = _get(root, "POSTGRES_PORT", "5432")
    return {
        # The control plane's database and role: the orchestrator works on its runs.
        "DATABASE_URL": f"postgres://ternakdata:{password}@127.0.0.1:{pg_port}/ternakdata",
        "INTERNAL_TOKEN": _get(root, "INTERNAL_TOKEN", ""),
    }


TARGETS: tuple[Target, ...] = (
    Target(
        example=".env.example",
        env=".env",
        secrets=(
            "POSTGRES_PASSWORD",
            "LAKEKEEPER_DB_PASSWORD",
            "CONTROL_PLANE_DB_PASSWORD",
            "OPENFGA_DB_PASSWORD",
            "LAKEKEEPER_ENCRYPTION_KEY",
            "RUSTFS_SECRET_KEY",
            "SECRETS_ENCRYPTION_KEY",
            "INTERNAL_TOKEN",
        ),
    ),
    Target(
        example="control-plane/.env.example",
        env="control-plane/.env",
        derive=_derive_control_plane,
    ),
    Target(
        example="orchestrator/.env.example",
        env="orchestrator/.env",
        derive=_derive_orchestrator,
    ),
)


# --- Reading and writing env files, keeping comments and order intact -------


class EnvFile:
    def __init__(self, lines: list[str], eol: str) -> None:
        self.lines = lines
        self.eol = eol

    @classmethod
    def read(cls, path: Path) -> EnvFile:
        text = path.read_bytes().decode("utf-8")
        eol = "\r\n" if "\r\n" in text else "\n"
        lines = re.split(r"\r?\n", text)
        if lines and lines[-1] == "":
            lines.pop()
        return cls(lines, eol)

    def clone(self) -> EnvFile:
        return EnvFile(list(self.lines), self.eol)

    def values(self) -> Values:
        values: Values = {}
        for line in self.lines:
            match = LINE.match(line)
            if match:
                values[match.group(1)] = unquote(match.group(2))
        return values

    def set(self, key: str, value: str) -> None:
        line = f"{key}={quote(value)}"
        for index, existing in enumerate(self.lines):
            match = LINE.match(existing)
            if match and match.group(1) == key:
                self.lines[index] = line
                return
        self.lines.append(line)

    def write(self, path: Path) -> None:
        content = self.eol.join(self.lines) + self.eol
        path.write_bytes(content.encode("utf-8"))


def unquote(raw: str) -> str:
    value = raw.strip()
    if value.startswith('"') and value.endswith('"') and len(value) >= 2:
        return re.sub(r'\\(["\\])', r"\1", value[1:-1])
    if value.startswith("'") and value.endswith("'") and len(value) >= 2:
        return value[1:-1]
    # A trailing comment only counts when whitespace precedes the #
    return re.split(r"\s+#", value, maxsplit=1)[0].strip()


def quote(value: str) -> str:
    if SAFE_UNQUOTED.match(value):
        return value
    escaped = re.sub(r'(["\\])', r"\\\1", value)
    return f'"{escaped}"'


def random_secret(num_bytes: int = 32) -> str:
    return secrets.token_urlsafe(num_bytes)


def main(argv: list[str]) -> int:
    check = "--check" in argv
    force = "-f" in argv or "--force" in argv

    unknown = [arg for arg in argv if arg not in ("--check", "-f", "--force")]
    if unknown or (check and force):
        message = (
            f"✗ Unknown option: {' '.join(unknown)}"
            if unknown
            else "✗ --check and --force cannot be used together"
        )
        print(message, file=sys.stderr)
        print("Usage: bun run setup-env [--check | -f | --force]", file=sys.stderr)
        return 1

    root_values: Values | None = None
    problems = 0

    for target in TARGETS:
        example_path = ROOT / target.example
        env_path = ROOT / target.env

        if not example_path.exists():
            print(f"✗ {target.example} not found", file=sys.stderr)
            return 1

        example = EnvFile.read(example_path)
        example_values = example.values()
        changes: list[str] = []
        issues: list[str] = []

        exists = env_path.exists()
        env: EnvFile | None = EnvFile.read(env_path) if exists and not force else None
        if env is None:
            if check:
                issues.append("missing")
            else:
                env = example.clone()
                action = "recreated" if exists else "created"
                changes.append(f"{action} from {target.example}")

        if env is not None:
            values = env.values()

            # New keys in .env.example that .env does not have yet
            for key, value in example_values.items():
                if key in values:
                    continue
                if check:
                    issues.append(f"{key} is missing")
                else:
                    env.set(key, value)
                    changes.append(f"{key} added")
            values = env.values()

            # Secrets that are still empty or a placeholder
            for key in target.secrets:
                value = values.get(key)
                is_placeholder = not value or value == example_values.get(key)
                if not is_placeholder:
                    continue
                if check:
                    issues.append(f"{key} is still a placeholder")
                else:
                    env.set(key, random_secret())
                    changes.append(f"{key} set to a random value")

            # Values derived from the root .env
            if target.derive is not None:
                if root_values is None:
                    issues.append("cannot be checked because the root .env is missing")
                else:
                    for key, expected in target.derive(root_values).items():
                        if values.get(key) == expected:
                            continue
                        if check:
                            issues.append(f"{key} does not match the root .env")
                        else:
                            env.set(key, expected)
                            changes.append(f"{key} synced with the root .env")

            if not check and changes:
                env.write(env_path)
            if target.env == ".env":
                root_values = env.values()

        if issues:
            problems += len(issues)
            print(f"✗ {target.env}")
            for issue in issues:
                print(f"    {issue}")
        elif changes:
            print(f"✓ {target.env}")
            for change in changes:
                print(f"    {change}")
        else:
            print(f"✓ {target.env} is complete")

    if problems > 0:
        if check:
            print("\nRun `bun run setup-env` to fix this.")
        return 1

    # PostgreSQL only applies passwords when its volume is first created.
    if force:
        print("\nRun `docker compose down -v` so the database uses the new passwords.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
