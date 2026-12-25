# Transformations

A **transformation** gets a [dbt](https://docs.getdbt.com) project from a **code source** and
runs it on Spark Connect, writing Iceberg tables and views into the catalogs of its Ternakdata
project. For other work, see [Where work belongs](./overview.md#where-work-belongs).

Its code reaches what its [run-as account](./jobs-and-runs.md#run-as-account) has a
[grant](./projects-and-catalogs.md#grants) on, in the project's active catalogs.

| Code source | Runs take |
|---|---|
| `git` | The latest commit of a branch or tag of a Git repository |
| `workspace` | The **version** published last from a folder of a shared [workspace](./workspaces.md) of the project, never the files as they are now |

## Configuring a transformation

| Field | Description |
|---|---|
| `kind` | `dbt` |
| `settings` | `project_dir`: the folder that holds `dbt_project.yml` (empty for the root) |
| `code` | Where the code is, with its own `kind`. `git`: `url`, `ref` (branch or tag, default `main`) and `username` (for a token; default `x-access-token`). `workspace`: `workspace_id` (a shared one's), its `folder` (empty for its top) and `main`, the project's `dbt_project.yml`, relative to the folder (`<project_dir>/dbt_project.yml`) |
| `code_secret` | The code source's secret, such as a Git access token for a private repository. Encrypted at rest and write-only. A new `code.url` removes it. `workspace` takes none |
| `catalog` | The catalog it writes to when its code names none: Spark's default (`spark.sql.defaultCatalog`) |
| `namespace` | The default Iceberg namespace, of models that do not set `+schema` |
| `run_as_id` | The service account its runs run as ([Run-as account](./jobs-and-runs.md#run-as-account)) |

Git URLs are `https://` (or `http://`). A run fetches the repository (and dbt packages)
online, then runs without the internet ([Run containers](./architecture.md#run-containers)).
Creating or changing a transformation refuses a catalog that is not active.
`GET /api/v1/transformation-kinds` and `GET /api/v1/code-sources` give the JSON Schemas of its
settings and run requests, and of each code source's settings; the console builds its form from
them.

**Edit**, on the transformation's page (owners), changes all of it but its code
source. A new catalog or namespace moves nothing: the next run writes there, and what it
wrote before stays.

## Publishing workspace code

Whoever has [use permission](./jobs-and-runs.md#use-permission) on the run-as account
**publishes** the code's folder: its files as saved become the transformation's
next **version**, numbered 1, 2, … Versions are kept. A run takes the latest one when it
starts and records its number (`code_version`); editing the files changes no run until
the next publish. Until a first version, the transformation cannot run: **Run** is off,
and the API refuses with `400` (`422` to the orchestrator for a run already queued).

A `requirements.txt` in the folder is resolved at publish, and its packages are installed
for the version's runs ([Packages](./workspaces.md#packages)). The version runs once they
are: until then **Run** is off, and the API refuses with `409` (`400` if they could not be
installed).

| Method and path, under `/api/v1/projects/{project}/transformations/{transformation}` | Does |
|---|---|
| `GET /changes` | The paths `added`, `changed` and `removed` since the latest version, `location_changed` if the workspace, folder or main file is another, and `environment_failed` if its packages could not be installed |
| `POST /versions` | Publish. `403` without use permission, `400` without the main file or when `requirements.txt` cannot be resolved, `413` past 50 MiB, `409` when nothing changed or `requirements.txt` changed while it was resolved |
| `GET /versions` | The versions, the latest first, each with its `environment`'s status |
| `GET /versions/{number}` | One version, with its files' paths, hashes and sizes, and its environment's lockfile and build log |

A version keeps its files' content, and says which workspace it came from: deleting them, or
the workspace, does not change it.
In the console, **Publish** is on the transformation's page and in the workspace editor
of its main file, and lists the changes first; **Versions** lists what was published.
[Python ingestions](./ingestion.md#python-ingestions) and
[scripts](./jobs-and-runs.md#scripts) publish their code the same way.

## How a run executes

1. Gets the code into an isolated temporary folder: a `git` run clones
   `--depth 1 --branch <ref>` of the repository and records the commit in the run's
   result; a `workspace` run writes the files of its version, which come in its spec.
2. Opens a Spark Connect session configured with **every active catalog** of the project,
   setting the transformation's catalog as `spark.sql.defaultCatalog` and its default
   namespace, created if new, as the one for names without a namespace: dbt puts the view it
   merges a snapshot from there. Models also read the files of the catalogs' volumes, and
   write those of the target catalog, by `volume://` path ([From Spark](./volumes.md#from-spark)).
3. Generates a temporary `profiles.yml` using dbt-spark's `session` method (`threads: 1`).
   Your repository does not need a `profiles.yml` and holds no credentials.
4. Runs `dbt deps` automatically if `packages.yml` or `dependencies.yml` is present, then
   runs the requested dbt command (`build`, `run` or `test`).
5. Records every model, test, seed and snapshot outcome (status, execution time, target
   relation and error message) in the run's result, then removes the temporary folder.

## Writing dbt projects for Ternakdata

See [dbt Shop](/examples/dbt-shop) for a complete working project.

### 1. Map `+schema` directly to Iceberg namespaces

By default, dbt prepends the target schema (`<default_namespace>_<custom_schema>`). Add
`macros/generate_schema_name.sql` so `+schema: shop_mart` writes directly to namespace
`shop_mart`:

```sql
{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ custom_schema_name | trim if custom_schema_name is not none else target.schema }}
{%- endmacro %}
```

The run-as account needs a `write` [grant](./projects-and-catalogs.md#grants) on the default
namespace and on each `+schema`, or one on the catalog. A grant on a namespace creates it; the
run could not.

### 2. Use the Iceberg file format

Configure table and incremental models with `file_format='iceberg'`. Incremental models
support Iceberg `MERGE INTO` upserts:

```sql
{{
    config(
        materialized='incremental',
        file_format='iceberg',
        incremental_strategy='merge',
        unique_key=['order_id', 'line_no']
    )
}}
```

A macro or hook that drops a table does what it does [in a script](./scripts.md#dropping-a-table).

### 3. Reading sources across catalogs

`dbt-spark` has no `database` field: models always write into the transformation's target
catalog. Sources in the same catalog specify only the namespace:

```yaml
sources:
  - name: shop_raw
    schema: shop_raw
    tables:
      - name: orders
```

To read a source table from **another active catalog** in the same Ternakdata project,
qualify `schema` as `<catalog>.<namespace>`:

```yaml
sources:
  - name: raw_orders
    schema: raw_lake.shop_raw
    tables:
      - name: orders
```

## Run parameters

When clicking **Run** (or **Run full refresh** in the **⋯** menu) or configuring a
[job](./jobs-and-runs.md), you can customize:

| Parameter | Default | Description |
|---|---|---|
| `command` | `build` | `build` (models, tests, seeds, snapshots in DAG order), `run` (models only) or `test` (tests only) |
| `select` | `[]` | dbt node selectors, one per entry (`fct_daily_sales`, `+fct_daily_sales`, `tag:nightly`, `path:models/marts`). Empty runs all nodes |
| `exclude` | `[]` | dbt node selectors to skip |
| `full_refresh` | `false` | Rebuilds incremental models from scratch (applies to `build` and `run`) |
