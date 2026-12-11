# Architecture

Ternakdata is a self-hosted lakehouse. It copies tables from source databases into
Iceberg, transforms them with dbt, runs both on schedules, and serves the data to people,
apps and AI agents. This page describes the repository as it is now. The project is
still unstable (see [CONTRIBUTING.md](https://github.com/moez-rd/ternakdata/blob/main/CONTRIBUTING.md)): any of this may change.

## Components

![Components and how they connect](images/system.svg)

| Component | Built with | What it does |
|---|---|---|
| [Control plane](https://github.com/moez-rd/ternakdata/tree/main/control-plane) | Python, FastAPI, SQLAlchemy (async), Alembic | The REST API, the MCP server, OIDC login, and the built console. The source of truth for projects, access, ingestions, jobs and runs |
| [Console](https://github.com/moez-rd/ternakdata/tree/main/console) | React 19, TanStack Router and Query, Vite, Bun | The web UI, bundled into the control plane image and served under `/console` |
| [Orchestrator](https://github.com/moez-rd/ternakdata/tree/main/orchestrator) | Rust, tokio, sqlx | Headless. Fires schedules, claims queued runs, starts runners, keeps logs, retries, cancels |
| [Ingest runner](https://github.com/moez-rd/ternakdata/tree/main/runners/ingest) | dlt | One run of an ingestion: PostgreSQL or MySQL tables, or REST API resources, into Iceberg |
| [dbt runner](https://github.com/moez-rd/ternakdata/tree/main/runners/dbt) | dbt-spark, over Spark Connect | One run of a dbt transformation: a dbt project from Git |
| PostgreSQL 17 | | Two databases: `ternakdata` (control plane and orchestrator) and `lakekeeper` |
| Lakekeeper | | Iceberg REST catalog |
| RustFS | | S3-compatible storage for table files |
| Spark Connect 4.1 | Iceberg extensions | The only engine: queries, endpoint calls and dbt |

The whole stack runs from [compose.yaml](https://github.com/moez-rd/ternakdata/blob/main/compose.yaml):
the backing services, the control plane (with the built console bundled into its image),
and the orchestrator (with the ingest and dbt runners bundled into its image). Published
ports bind to `127.0.0.1` by default. The control plane reaches the other parts through
ports in `control_plane/ports.py` (`CatalogServer`, `ObjectStorage`, `QueryEngine`),
implemented in `lakekeeper/`, `s3/` and `spark/`, and reaches a connection's system through
its [connector](#connectors).

## Data hierarchy

![Project, catalog, namespace, table](images/hierarchy.svg)

- A **project** is a Lakekeeper project with the same id. Everything else belongs to one.
- A **catalog** is a Lakekeeper warehouse with the same id. It has its own bucket in RustFS
  and is called by its slug in Spark SQL.
- A **namespace** is an Iceberg namespace, which Spark SQL and dbt call a schema. A table
  is addressed in full as `catalog.namespace.table`.
- A **query endpoint** is a fixed query with typed `:parameters`. Its project's members
  call it, and so do the consumers it is shared with. Consumers do not need to be members.

## Runs

![How a run goes](images/runs.svg)

- A run belongs to a **target**: an ingestion or a transformation. Each target has at most
  one active run.
- A **job** runs a target with set parameters, on a cron **schedule**, or **after** another
  target succeeds, and **retries** failed runs. The orchestrator queues these runs itself.
- Runners keep nothing between runs. The spec (with secrets) goes in through stdin, the
  log comes out through stderr, and the result is the last line of stdout. The orchestrator
  starts the runner the control plane names for the target (`RUNNERS` maps names to
  commands), reads only its `status` and `error`, and stores its `result` as given in
  `runs.result`. The control plane types that result by target family.
- Runs can be cancelled, and they fail after `RUN_TIMEOUT_SECONDS`. Runs of an
  orchestrator that dies fail once their lease runs out.
- Details: [orchestrator/README.md](https://github.com/moez-rd/ternakdata/blob/main/orchestrator/README.md).

## Identity and access

![Who trusts whom](images/identity.svg)

- Logins come from any OIDC identity provider. Keycloak is only an example
  ([Keycloak IdP](/examples/idp-keycloak)).
- Only **registered** users get in. A **person** is registered by email and logs in at
  the IdP.
- A **service account** is a user for an app, a job or an AI agent, with a unique name. It
  calls the API and the MCP server with a **Ternakdata token** (`tdk_…`), with an IdP token
  from its client credentials (then it also has the IdP subject), or both. A token acts as
  its account, with all the account's access.
- Ternakdata keeps only a token's SHA-256 hash and checks it in the database at every
  request, so revoking works at once. Tokens work without an IdP too: a request with no
  token is then the local admin, and one with a `tdk_` token is its service account.
- Access checks live in the service layer (`control_plane/access.py`), so the API, the
  MCP server and the console all follow the same rules.

| Who | May |
|---|---|
| Platform admin | Register people, manage service accounts and their tokens, create and delete projects, everything in every project |
| Project owner | Manage members (people and service accounts), settings, catalogs, connections, ingestions, transformations, jobs and endpoints (including sharing endpoints) |
| Project member | Explore catalogs and tables, run SQL queries, call the project's endpoints, view definitions, and start and cancel runs |
| Consumer | Call the endpoints shared with them, nothing else |

To anyone who is not a member, a project does not exist (404).

## Repository

```text
compose.yaml       PostgreSQL, Lakekeeper, RustFS, Spark Connect, control plane (+ console), orchestrator
deploy/compose/    database init scripts, the Spark image
control-plane/     src/control_plane/<feature>/ (models, schemas, service, router), migrations/, tests/, Dockerfile (bundles the console)
console/           src/routes/ (pages), src/api/ (typed client), src/components/, src/connectors/ (per-kind form overrides)
orchestrator/      the Rust orchestrator and its Dockerfile (bundles the runners)
runners/           ingest/ and dbt/
packages/          connectors/: one folder per kind of connection, shared by the control plane and the ingest runner; _template/ to copy; tests/contract/
examples/          an IdP (Keycloak), a source for each connector (PostgreSQL, MySQL, REST API), a dbt project
scripts/           setup-env: creates the .env files
docs/              these pages (Markdown), connectors/ (one page per connector) and the Docusaurus site: docusaurus.config.ts, sidebars.ts, src/ (home page, theme), public/ (logo)
```

Commands are in the root [package.json](https://github.com/moez-rd/ternakdata/blob/main/package.json): `bun run setup-env`
creates `.env`, and `docker compose up -d` (or `bun run up`) starts the stack and runs
database migrations.

## Connectors

A connection's **kind** (`postgres`, `rest_api`) names its **connector**: a folder of
[`packages/connectors`](https://github.com/moez-rd/ternakdata/tree/main/packages/connectors)
(`ternakdata-connectors`). The control plane and the ingest runner install it as a path
dependency.

| File | Holds | Used by |
|---|---|---|
| `models.py` | `Settings` (how to reach the system, and its `address`), `Source` (what an ingestion reads: a list of items, each copied into a table) | both |
| `probe.py` | `Probe`: one method per capability (`check`, `list_objects`, `sample`) | control plane (`probe` extra: asyncpg, httpx) |
| `read.py` | The dlt source for a run | ingest runner (`read` extra: dlt) |
| `__init__.py` | The `Connector`: kind, title, models, secret, capabilities, and lazy imports of the two above | `registry.py` |

`registry.py` lists every connector by kind, and nothing else branches on a kind. The API
unions (`ConnectionCreate`, `ConnectionRead`, `IngestionSource`) and the runner's `RunSpec`
are built from it, one variant per kind, told apart by `kind`. Each connection keeps one
sealed secret; its `Settings` say whether it needs one.

A connector's **capabilities** say what it can do beyond `check`: `list_objects`, `sample`,
`incremental` (an item's `cursor`) and `merge` (the `merge` mode). The contract tests hold
every registered connector to them, and to its example source (below). A `Source` names the
field that lists its items (`items_field`) and, for `list_objects`, the field it lists within
(`scope_field`, such as `db_schema`).

The console asks `GET /api/v1/connectors` for each kind's capabilities and the JSON Schemas
of its `Settings` and `Source`. `SchemaForm.tsx` renders the forms from those schemas, and
buttons and controls (Show tables, Try, cursors, merge) appear from capabilities, never from
kind names. A connector whose forms need more registers an override in
`console/src/connectors/index.ts`, as `rest_api/` does for its auth and resources. Adding a
connector is a folder and a line in `CONNECTORS`; the console needs code only for an
override.

Each connector also has an example source in `examples/source-<kind>/` and a page in
`docs/connectors/<kind>.md`. `tests/contract/` runs for every kind in the registry against its
example, started by `tests/<kind>/live.py`, and fails when the example or the page is missing.
`_template/` is the folder to copy; [Adding a connector](https://github.com/moez-rd/ternakdata/blob/main/CONTRIBUTING.md#adding-a-connector)
lists what a contributor touches.

## Transformation kinds and code sources

A transformation has two axes, each a registry in
[`control-plane/src/control_plane/transformations/`](https://github.com/moez-rd/ternakdata/tree/main/control-plane/src/control_plane/transformations):

| Axis | Registry | Each entry holds | Today |
|---|---|---|---|
| **Kind** (what the code is) | `kinds/registry.py` | Settings and run request models, the runner's name (in `RUNNERS`), and how to build that runner's spec | `dbt.py` |
| **Code source** (where the code is) | `code_sources/registry.py` | Settings model, secret label, and its part of a runner's spec (`code`) | `git.py` |

`transformations` stores `kind` and `settings`, `code` (the code source's settings, with its
own `kind`) and one sealed `code_secret`. Any kind may take code from any code source.

A runner owns its spec. The dbt runner exports the spec's JSON Schema (`dbt-runner
--print-schema` into `runners/dbt/spec.schema.json`, kept current by its tests), and a
control-plane test checks the specs it builds against that file. The console asks
`GET /api/v1/transformation-kinds` and `GET /api/v1/code-sources` for the JSON Schemas and
renders the forms with `SchemaForm.tsx`. Adding a kind or a code source is a module and a
line in its registry, plus its runner.

## Known gaps

- **Lakekeeper allows everything** to any valid IdP token. Someone who reaches it can
  read and write every table, whatever their projects. Spark Connect has no
  authentication at all. Both are safe only while bound to `127.0.0.1`.
- **No alerts** when a run fails.
- **No Iceberg maintenance**: snapshots, small files and orphan files pile up.
- **Three connectors**: PostgreSQL, MySQL / MariaDB (no binlog CDC: changes come from a cursor column), and REST APIs that answer JSON to GET.

## Deliberately deferred

- Grants per catalog, a viewer role, mapping IdP groups to roles, invitation emails.
- OpenFGA, so that Lakekeeper enforces Ternakdata's access.
- A BI protocol (Flight SQL) and caching for endpoints.
- Other engines: Spark is the only one.
