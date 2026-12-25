# Architecture

Ternakdata is a self-hosted lakehouse. It copies tables from source databases into
Iceberg, transforms them with dbt, runs both on schedules, and serves the data to people,
apps and AI agents. This page describes the repository as it is now. The project is
still unstable (see [CONTRIBUTING.md](https://github.com/moez-rd/ternakdata/blob/main/CONTRIBUTING.md)): any of this may change.

## Components

![Components and how they connect](images/system.svg)

| Component | Built with | What it does |
|---|---|---|
| [Control plane](https://github.com/moez-rd/ternakdata/tree/main/control-plane) | Python, FastAPI, SQLAlchemy (async), Alembic | The REST API, the MCP server, OIDC login, the issuer of machine identities, and the built console. The source of truth for projects, access, ingestions, jobs and runs |
| [Console](https://github.com/moez-rd/ternakdata/tree/main/console) | React 19, TanStack Router and Query, Vite, Bun | The web UI, bundled into the control plane image and served under `/console` |
| [Orchestrator](https://github.com/moez-rd/ternakdata/tree/main/orchestrator) | Rust, tokio, sqlx | Headless. Fires schedules, claims queued runs, starts each in a run container, keeps logs, retries, cancels. Builds environments |
| [dlt runner](https://github.com/moez-rd/ternakdata/tree/main/runners/dlt) | dlt | One run of an ingestion: PostgreSQL or MySQL tables, REST API resources, files of a volume or the dlt source of its Python code, into Iceberg; or S3 files into a volume |
| [dbt runner](https://github.com/moez-rd/ternakdata/tree/main/runners/dbt) | dbt-spark, over Spark Connect | One run of a dbt transformation: a dbt project, on a Spark it starts in its run container |
| [Python runner](https://github.com/moez-rd/ternakdata/tree/main/runners/python) | PySpark (Spark Connect client), fsspec, nbclient | One run of a Python file or a notebook, in a process of its own, with a Spark it starts in its run container on first use |
| [Volume file system](https://github.com/moez-rd/ternakdata/tree/main/runners/volume-fs) | Java, Hadoop `FileSystem` | Spark's `volume://` paths, in the Spark image: each S3 request signed by the control plane's volume signer |
| [Catalog without tables](https://github.com/moez-rd/ternakdata/tree/main/runners/spark-catalog) | Java, Spark `TableCatalog` | In the runner image: refuses tables in `spark_catalog`, and tables named without a catalog in a Python run without a default one, saying what to write |
| [Backup](https://github.com/moez-rd/ternakdata/tree/main/backup) | Python, restic, PostgreSQL's tools | Copies the whole platform every day, encrypted, to S3 storage or a folder ([Backup](./backup.md)). Does nothing until one is set. Shares two tables with the control plane, which shows [how backups go](./backup.md#in-the-api) and passes requests on |
| PostgreSQL 17 | | Three databases: `ternakdata` (control plane and orchestrator), `lakekeeper` and `openfga` |
| Lakekeeper | | Iceberg REST catalog. Trusts only the control plane's issuer |
| OpenFGA | | Lakekeeper's authorization: which subject may do what on which catalog |
| RustFS | | S3-compatible storage for table files, one bucket per catalog |
| Spark Connect 4.1 | Iceberg extensions | The only engine. The shared server runs the SQL the control plane checks (queries, endpoint calls); each run of a transformation or a script starts its own |

The whole stack runs from [compose.yaml](https://github.com/moez-rd/ternakdata/blob/main/compose.yaml):
the backing services, the control plane (with the built console bundled into its image),
the orchestrator, the runner image it makes run containers from (every runner, with
Java and Spark), and the backup service. Published ports bind to `127.0.0.1` by default. The control plane reaches the other parts through
ports in `control_plane/ports.py` (`CatalogServer`, `ObjectStorage`, `QueryEngine`),
implemented in `lakekeeper/`, `s3/` and `spark/`, and reaches a connection's system through
its [connector](#connectors).

## Data hierarchy

![Project, catalog, namespace, table](images/hierarchy.svg)

- A **project** is a Lakekeeper project with the same id. Everything else belongs to one.
- A **catalog** is a Lakekeeper warehouse with the same id. It has its own bucket in RustFS
  and is called by its name in SQL.
- A **namespace** is an Iceberg namespace, which Spark SQL and dbt call a schema. A table
  is addressed in full as `catalog.namespace.table`.
- A **volume** is a folder of files in a namespace, beside its tables, kept in the
  control plane's database. Its files sit in the catalog's bucket under
  `volumes/<volume id>/`, apart from the tables' files, and have logical paths
  `volume://<catalog>/<namespace>/<volume>/<path>`. `control_plane/volumes/paths.py` checks
  every path and builds every key; `control_plane/volumes/storage.py` is the only control
  plane code that reaches RustFS for them ([Volumes](/volumes)), and `control_plane/volumes/signer.py`
  signs the S3 requests of runs and Spark for them ([From runs](/volumes#from-runs),
  [From Spark](/volumes#from-spark)). Files go through the control plane
  both ways, uploads in parts (multipart uploads), streamed. Open uploads are rows of
  `volume_uploads`; a background task aborts those older than 24 hours.
- A **workspace** is a tree of code files in a project, private to a member or shared with
  the project ([Workspaces](/workspaces)). What people write lives in PostgreSQL:
  `workspace_files` maps a path to a hash, `workspace_blobs` a hash (Git's blob hash) to
  the content, stored once. A background task deletes blobs nothing uses, neither a file
  nor a published version.
  `control_plane/paths.py` checks paths for volumes and workspaces alike;
  `control_plane/workspaces/file_types/` is the registry of file types, keyed by extension.
  The console picks an editor by the type's `editor` (`console/src/features/workspaces/editors/`),
  never by extension: a new file type of a known editor needs no console code.
- A **query endpoint** is a fixed query of a project with typed `:parameters`. A
  **collection** gives a set of them to **consumers**, who need not be members, over the
  protocols it enables; an endpoint can be in many. See [Sharing objects and protocols](#sharing-objects-and-protocols).

## Runs

![How a run goes](images/runs.svg)

- A run belongs to a **target**: an ingestion, a transformation or a script. Each target has at
  most one active run.
- A **job** runs a target with set parameters, on a cron **schedule**, or **after** another
  target succeeds, and **retries** failed runs. The orchestrator queues these runs itself.
- A **script** (`control_plane/scripts/`) is a job's own Python file or notebook, deleted with it.
  Its row in `targets` has the job's id and name, and `jobs.parameters` holds its parameters.
- Each run runs in a **run container** of its own, made from the runner image and removed
  when the run ends, never reused. The orchestrator starts `<runner>-runner` in it, the
  runner the control plane names for the target ([Run containers](#run-containers)).
- Runners keep nothing between runs. The spec (with secrets) goes in through stdin, the
  log comes out through stderr, and the result is the last line of stdout. The orchestrator
  reads only the result's `status` and `error`, and stores its `result` as given in
  `runs.result`. The control plane types that result by target family.
- A run signs in to Lakekeeper as its run-as account, with one **run token**, which it
  renews at the control plane while it runs ([Run tokens](/jobs-and-runs#run-tokens)).
- Table files go through Lakekeeper (remote signing), volume files through the control
  plane's volume signer. An ingestion run into tables also gets temporary RustFS keys for
  dlt's own files, limited to its namespace ([Storage keys](/jobs-and-runs#storage-keys));
  one into a volume gets none. No run gets RustFS's root key.
- A notebook's run keeps the executed notebook as its **output**: the runner sends it to
  the control plane (`runs/outputs_router.py`) with its run token, and the
  control plane keeps it in bucket `ternakdata-run-outputs` under
  `<target id>/<run id>/`, apart from catalogs, deleted with the target
  ([Run outputs](/scripts#run-outputs)).
- Runs can be cancelled, and they fail after `RUN_TIMEOUT_SECONDS`. Runs of an
  orchestrator that dies fail once their lease runs out.
- Details: [orchestrator/README.md](https://github.com/moez-rd/ternakdata/blob/main/orchestrator/README.md).

### Run containers

A run sees only its spec: one run cannot read another's secrets, files or processes, nor
reach what it has no business with.

| | A run container |
|---|---|
| Environment | None of the orchestrator's: only the image's own variables |
| Network | `runs-internet`, then `runs`. Both hold only the control plane, Lakekeeper and RustFS: PostgreSQL, OpenFGA, the shared Spark Connect and the orchestrator are out of reach. `runs` has no internet |
| Internet | Ingestions: the whole run, as they read outside systems. Transformations and scripts: only while the runner fetches the code (Git, dbt packages). It then says so, the orchestrator moves the container to `runs`, and the runner waits for that before any of the code runs |
| Limits | `RUN_CPUS`, `RUN_MEMORY` (no swap; a run over it is stopped and fails), 4096 processes, `RUN_TIMEOUT_SECONDS` |
| Privileges | A non-root user, no Linux capabilities, no privilege gain, no Docker socket |
| Mounts | Only its version's [environment](#environments), read-only at `/environment` |
| Spark | A run of a transformation or a script starts a Spark Connect server in its container, listening on `127.0.0.1` only, with half of `RUN_MEMORY`. A run's code (a UDF, a jar) runs there, never on the shared server |
| Output | Read live by the orchestrator; Docker keeps no copy |

The orchestrator makes them through the Docker Engine's socket (the `docker`
**launcher**). A container left by an orchestrator that stopped is removed by the next one
that looks, within 30 seconds.

### Environments

An **environment** holds the Python packages of a published version's `requirements.txt`
([Packages](/workspaces#packages)). The control plane resolves the file into a lockfile at
publish and queues the environment, keyed by the lockfile's SHA-256, in `environments`
(`control_plane/environments/`); versions with the same lockfile share one. An orchestrator
claims it as it claims runs (`environments_queued`, a lease) and builds it:

| | A build container |
|---|---|
| Does | `uv pip sync` of the lockfile, from stdin: wheels only, each checked against its hash, into a Docker volume (`<scope>-environment-<hash>`) at `/environment` |
| Network | `builds`, made by the orchestrator: the internet, and nothing of the platform nor of other builds |
| Secrets | None, and none of the orchestrator's environment |
| Limits and privileges | Those of a run container |
| Log | Its stderr, on the environment (1 MB at most), shown on the version |

A version whose environment is not `ready` does not run. Every 30 seconds an orchestrator
queues again the builds of an orchestrator that died and the ready environments whose volume
is gone, and removes the volumes of environments that are no more. The control plane
deletes the environments no version uses every 15 minutes.

## Identity and access

![Who trusts whom](images/identity.svg)

- Logins come from any OIDC identity provider. Keycloak is only an example
  ([Keycloak IdP](/examples/idp-keycloak)). The IdP proves who a person is, nothing more.
- Ternakdata issues every machine identity itself: the control plane is an OIDC
  **issuer** (`control_plane/issuer/`) that signs its own token and those of runs and query
  sessions, and Lakekeeper trusts only it
  ([Machine identities](/authentication#machine-identities)).
- Lakekeeper enforces what each of those tokens may touch, with grants kept in
  OpenFGA ([Catalog grants](/authentication#catalog-grants)). A query session signs in as the
  person or service account that runs the query, to read only. A run signs in as its run-as
  account. No token reaches a catalog of another project.
- **Grants** say which catalogs, namespaces, tables and volumes the people, service accounts and
  groups (`control_plane/groups/`) of a project read and write
  ([Grants](/projects-and-catalogs#grants)). PostgreSQL holds them
  (`control_plane/grants/`): `access.py` answers from there what a subject reaches, which also
  decides what the console, the API and MCP list, who may work with volumes and namespaces, and what the
  volume signer signs. `missing.py` tells which grants a run-as account lacks. Lakekeeper knows no volumes; for the rest
  `applier.py` makes Lakekeeper match, in the request that changes a grant, a group or a member. While
  Lakekeeper is down the change waits, and `losses.py` keeps new tokens from who loses by it.
  `after_runs.py` looks each second for runs that ended, and puts right the access to what
  they created, renamed and dropped. `full_check.py` compares everything at every start and
  every hour, and puts right what was changed in Lakekeeper itself.
- Only **registered** users get in. A **person** is registered by email and logs in at
  the IdP. No IdP token is accepted anywhere else.
- A person's **AI agent** signs in through the control plane, the authorization server of
  `/mcp` (`control_plane/oauth/`): the person consents, and the agent acts as them with
  `tdo_` tokens, listed as a **connected app** ([AI Agents & MCP](/agents-and-mcp#signing-an-agent-in)).
- A **service account** is a user for apps, targets and query endpoints. It belongs to
  one project, with a name unique there, and is always a member of it, never an owner. Each
  target names the one [its runs run as](/jobs-and-runs#run-as-account), and each query endpoint
  the one [its calls run as](/data-sharing#run-as-account). It calls the API and the
  MCP server with **Ternakdata tokens** (`tdk_…`), each acting as its account with all the
  account's access.
- Ternakdata keeps only a token's SHA-256 hash and checks it in the database at every
  request, so revoking one or disabling its account works at once. `tdk_` tokens work
  without an IdP too: a request with no token is then the local admin.
- Access checks live in the service layer (`control_plane/access.py`), so the API, the
  MCP server and the console all follow the same rules.

| Who | May |
|---|---|
| Platform admin | Register people, register MCP clients, create and delete projects, everything in every project |
| Project owner | Read and write every catalog; manage members, groups, service accounts, their tokens and who may use them, settings, catalogs, grants, connections, ingestions, transformations, jobs, query endpoints and collections (their endpoints and consumers) |
| Project member | Explore, and query with SQL, the catalogs, namespaces and tables they may read, work with the volumes, files and namespaces that their grants reach, and with workspaces, call the project's query endpoints, view definitions and service accounts (not their tokens), start runs with default parameters, run jobs and cancel runs |
| Project member with [use permission](/jobs-and-runs#use-permission) on a service account | Also publish the transformations and jobs' scripts that run as it, start them and its other targets with any parameters, and see its [runs' details](/jobs-and-runs#run-details) |
| Consumer | Call the endpoints of the collections given to them, nothing else |

To anyone who is not a member, a project does not exist (404).

### Object storage access

| Who | RustFS key | Reaches |
|---|---|---|
| RustFS, `rustfs-setup` | Root (`RUSTFS_ACCESS_KEY`) | Everything. `rustfs-setup` (`control_plane/s3/setup.py`) creates the control plane's user at every start |
| Control plane, Lakekeeper | The control plane's own user (`CONTROL_PLANE_S3_ACCESS_KEY`) | Buckets `ternakdata-*` only, catalogs' and `ternakdata-run-outputs`: create, empty and delete them, read and write their objects. No other bucket, no bucket policy or setting, no user or policy change |
| Ingestion runs | Temporary keys made from that user | Their namespace's prefix ([Storage keys](/jobs-and-runs#storage-keys)) |
| Backup service | None | Every file, read-only, in RustFS's data volume |
| [Restore](./backup.md#restore) | None | Fills RustFS's data volume while it is empty |
| Runs, Spark | None | Table files through Lakekeeper's remote signing, volume files through the control plane's [volume signer](/volumes#from-runs), run outputs through the control plane |

## Repository

```text
compose.yaml       PostgreSQL, OpenFGA, Lakekeeper, RustFS, Spark Connect, control plane (+ console), orchestrator, runner image, backup
control-plane/     src/control_plane/<feature>/ (models, schemas, service, router), migrations/, tests/, Dockerfile (bundles the console)
console/           src/routes/ (pages), src/features/<feature>/ (its queries, components, helpers), src/components/ and src/lib/ (shared)
orchestrator/      the Rust orchestrator and its Dockerfile
runners/           dlt/, dbt/, python/, volume-fs/ (Spark's volume:// file system, Java), spark-catalog/ (the catalog without tables of a Python run's Spark, Java), and the Dockerfile of the runner image and the Spark image
backup/            the backup service and its Dockerfile
packages/          connectors/: one folder per kind of connection, shared by the control plane and the dlt runner; _template/ to copy; tests/contract/
examples/          an IdP (Keycloak), a source for each connector (PostgreSQL, MySQL, REST API, S3), a dbt project, a Python file and a notebook for jobs, and a Python ingestion
scripts/           install.sh and install.ps1: the installer; restore.sh and restore.ps1: restore a backup; setup-env.sh and setup-env.ps1: create .env
docs/              these pages (Markdown), connectors/ (one page per connector), examples/, images/, and agents/ (for coding agents, not on the site)
website/           the Docusaurus site that shows docs/: docusaurus.config.ts, sidebars.ts, src/ (home page, theme), public/ (logo, openapi.json)
```

Commands are in the root [package.json](https://github.com/moez-rd/ternakdata/blob/main/package.json): `scripts/setup-env.sh`
creates `.env` ([Configuration](./configuration.md)), and `docker compose up -d` (or `bun run up`) starts the stack and runs
database migrations.

## Connectors

A connection's **kind** (`postgres`, `rest_api`) names its **connector**: a folder of
[`packages/connectors`](https://github.com/moez-rd/ternakdata/tree/main/packages/connectors)
(`ternakdata-connectors`). The control plane and the dlt runner install it as a path
dependency.

| File | Holds | Used by |
|---|---|---|
| `models.py` | `Settings` (how to reach the system, and its `address`), `Source` (what an ingestion reads: a list of items, each copied into a table) | both |
| `probe.py` | `Probe`: one method per capability (`check`, `list_objects`, `sample`) | control plane (`probe` extra: asyncpg, boto3, httpx) |
| `read.py` | The dlt source for a run | dlt runner (`read` extra: dlt, s3fs) |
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

A connector **reads** `rows` (each item into a table) or `files` (each item's files into a
folder of a volume; `list_objects` lists folders, `sample` lists files). For files, `read`
gives dlt file items with an `etag` each; the dlt runner copies them itself, without a dlt
pipeline, comparing each with its copy ([Files into a volume](/ingestion#files-into-a-volume)).

An ingestion with no connection reads a **volume source** (`ternakdata_connectors/volume.py`):
not a connector, since it reads no external system. The dlt runner lists and reads its files
through the volume signer (`dlt_runner/volume_source.py`) and loads them like any rows
([Files of a volume into tables](/ingestion#files-of-a-volume-into-tables)).

A **Python ingestion** (`ternakdata_connectors/python.py`) runs a published workspace file's
dlt source instead (`dlt_runner/code.py`), with a connection of any kind or none. The
`custom` connector has settings and a secret but no `Source`: only code reads it, so it is
in `CONNECTORS` but not in `READERS`, the connectors ingestions read through, from which the
`IngestionSource` union and the runner's `RunSpec` are built
([Python ingestions](/ingestion#python-ingestions)).

The console asks `GET /api/v1/connectors` for each kind's capabilities and the JSON Schemas
of its `Settings` and `Source`. `SchemaForm.tsx` renders the forms from those schemas, and
buttons and controls (Show tables, Try, cursors, merge) appear from capabilities, never from
kind names. A connector whose forms need more registers an override in
`console/src/features/connections/connectors/index.ts`, as `rest_api/` does for its auth and resources. Adding a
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
| **Kind** (what the code is) | `kinds/registry.py` | Settings and run request models, the runner's name (`<name>-runner` in the runner image), and how to build that runner's spec | `dbt.py` |
| **Code source** (where the code is) | `code_sources/registry.py` | Settings model, secret label (if any), whether runs run only published versions, and its part of a runner's spec (`code`) | `git.py`, `workspace.py` |

`transformations` stores `kind` and `settings`, `code` (the code source's settings, with its
own `kind`) and one sealed `code_secret`. `scripts` stores the last two in the same way
(`targets/code.py`), with the file to run in `code` for Git too. Any kind may take code from
any code source; a kind checks a workspace source's main file (`check_main`). A run's spec
names every active catalog of the project, whatever the kind. A script's run records the file it
runs in `runs.main_file` when its spec is built: the version's main file, or for Git the one in
`code`. A run of a notebook keeps an output, and gets `output_uri` in its spec.

Code from a workspace runs as published (`versions/service.py`), for any target whose
`workspace_code()` names a folder and main file: a transformation's, a Python ingestion's
or a script's. `targets.workspace_id` says in which workspace, and keeps that one from being
deleted. A version is a manifest, `target_version_files` mapping its paths to workspace
blob hashes, and `targets.published_version` names the latest. A run records the version it
ran in `runs.code_version` when its spec is built, and the spec carries the version's files,
so the runner needs nothing but its spec. A version with packages also names its environment
(`target_versions.environment_hash`), which the run's spec passes to the orchestrator.

A runner owns its spec. The dbt and Python runners export their spec's JSON Schema
(`<name>-runner --print-schema` into `runners/<name>/spec.schema.json`, kept current by
their tests), and a control-plane test checks the specs it builds against that file.

The Python runner runs the main file in a child process that gets only a context file
(catalogs, run token, parameters), never the spec with the Git token. The `ternakdata`
module reads it: `spark` starts the run's own Spark Connect server on first use, and
renews the run token; `volume://` paths work in pandas through an fsspec file system that
the volume signer signs. A notebook runs in that child process with nbclient, its cells on
an IPython kernel; the executed notebook is the run's output.

The console asks `GET /api/v1/transformation-kinds` and `GET /api/v1/code-sources` for the JSON
Schemas and renders the forms with `SchemaForm.tsx`. Adding a kind or a code source is a module
and a line in its registry, plus a kind's runner, installed in the runner image.

## Sharing objects and protocols

A collection holds objects and is read over protocols. Both live in
[`control-plane/src/control_plane/sharing/`](https://github.com/moez-rd/ternakdata/tree/main/control-plane/src/control_plane/sharing):

| Part | Where | What it holds | Today |
|---|---|---|---|
| **Object** (what a collection holds) | `objects/` | Its models and helpers; its table in `models.py` | `query_endpoint.py` |
| **Protocol** (how a collection is read) | `protocols/registry.py` | Kind, title, the object kinds it reads, and its router | `http.py` |

`collections.protocols` lists the protocols a collection enables. `main.py` mounts every
protocol's router; each call names its protocol, and the service lets a consumer through when
one of their collections holds the endpoint and enables it (404 otherwise). Members of the
project need no collection. `GET /api/v1/sharing-protocols` lists them for the console. MCP's
`call_endpoint` reads over HTTP.

## Known gaps

- **Spark Connect has no authentication** at all. The shared server is safe only while
  bound to `127.0.0.1`, and runs cannot reach it.
- **Runs share their networks**: a run could reach a port another run opens beyond its
  own `127.0.0.1`. The runners open none.
- **No disk limit per run**: Docker cannot cap a container's own files on overlay2.
- **The orchestrator holds the Docker socket**, which gives root on the host. It runs no
  user code, and run and build containers get no socket.
- **Builds reach the whole internet**, not only PyPI: there is no egress allowlist.
- **No alerts** when a run or a backup fails: only the console, its log and the API say so.
- **No Iceberg maintenance**: snapshots, small files and orphan files pile up.
- **Three connectors**: PostgreSQL, MySQL / MariaDB (no binlog CDC: changes come from a cursor column), and REST APIs that answer JSON to GET.

## Deliberately deferred

- A viewer role, mapping IdP groups to roles, invitation emails.
- Table objects, and the Postgres, Iceberg REST and Flight SQL protocols.
- Caching for endpoints.
- Other engines: Spark is the only one.
