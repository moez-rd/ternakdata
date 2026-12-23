# Control plane

Ternakdata's HTTP control plane (FastAPI, async SQLAlchemy, Alembic): serves the REST API
(`/api/v1`), the MCP server (`/mcp`) and its authorization server (`/oauth`), OpenID Connect
login (`/auth`), the internal run-spec API for the orchestrator (`/internal/v1`), and the
built web console (`/console`).

```sh
docker compose up -d             # starts it with the rest of compose.yaml (including migrations)
docker compose up -d --build     # rebuilds after changing control-plane/ or console/
```

The image ([`Dockerfile`](Dockerfile)) bundles the control plane's Python environment,
Alembic migrations, and the built console (`console/dist`). In compose, configuration comes
from the root `.env` (see [`.env.example`](../.env.example)).

## Development

To work on the control plane directly on the host (needs [`uv`](https://docs.astral.sh/uv/)
and Python 3.15+):

```sh
docker compose stop control-plane
bun run control-plane:migrate    # apply Alembic schema migrations
bun run control-plane:dev        # uvicorn with reload at http://127.0.0.1:8000
bun run control-plane:check      # ruff lint, ruff format --check, ty typecheck
bun run control-plane:test       # pytest, in parallel
bun run control-plane:test tests/jobs   # one folder, file or test
```

The tests have a PostgreSQL server of their own, in memory
([`tests/compose.yaml`](tests/compose.yaml)): the script starts it and leaves it up. They
never use the database of `.env`. `TEST_DATABASE_URL` names another server, as in CI; its
user must be allowed to create databases. Add `-n 0` to run in one process, as for a debugger.

The tests of the control plane's RustFS user (`tests/test_s3_setup.py`) also run against a
real RustFS when `TEST_RUSTFS_URL`, `TEST_RUSTFS_ACCESS_KEY` and `TEST_RUSTFS_SECRET_KEY`
(its root key, such as the stack's on `http://127.0.0.1:9000`) are set, as in CI.

On the host it reads the root `.env` too. The addresses compose gives it (`DATABASE_URL`,
`LAKEKEEPER_URL`, `S3_*`, `SPARK_CONNECT_URL`) are built from that file's passwords and
ports with host `127.0.0.1`; run specs keep the compose service names (`*_INTERNAL`),
as runs run in containers on the compose networks. Any of them set in the environment
wins.

Lakekeeper and Spark reach the control plane's issuer at `ISSUER_URL`, and the
orchestrator reaches it at `CONTROL_PLANE_URL`, so a control plane on the host must be
reachable from the containers too. Set `ISSUER_URL=http://host.docker.internal:8000` and
`CONTROL_PLANE_URL=http://host.docker.internal:8000` in the root `.env` and recreate them
without the control plane container:
`docker compose up -d --no-deps --force-recreate lakekeeper spark-connect orchestrator`.
Run containers cannot reach the host, so runs cannot renew their run tokens there: a run
longer than `RUN_TOKEN_LIFETIME` fails. Raise it (up to `PT1H`) while developing.
Compose maps `host.docker.internal` to the Docker host's gateway. Docker Desktop forwards
it to the host's `127.0.0.1`; with another engine (a Linux VM, WSL), check that a
container reaches the control plane there before relying on it. For frontend hot reload, run
`bun run console:dev` at `http://localhost:5173/console/` (Vite proxies `/api` and `/auth`
to port `8000`).
