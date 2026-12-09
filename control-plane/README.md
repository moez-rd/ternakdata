# Control plane

Ternakdata's HTTP control plane (FastAPI, async SQLAlchemy, Alembic): serves the REST API
(`/api/v1`), the MCP server (`/mcp`), OpenID Connect login (`/auth`), the internal run-spec
API for the orchestrator (`/internal/v1`), and optionally the built web console
(`/console`).

## Run it

From the repository root, after `bun run setup-env` and `docker compose up -d`:

```sh
bun run control-plane:migrate    # apply Alembic schema migrations
bun run control-plane:dev        # uvicorn with reload at http://127.0.0.1:8000
```

Configuration is read from `control-plane/.env` (created by `bun run setup-env` from
[`.env.example`](.env.example)).

## Development

```sh
bun run control-plane:check      # ruff lint, ruff format --check, ty typecheck
bun run control-plane:test       # pytest against an isolated PostgreSQL schema
```
