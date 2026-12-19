# Transformations

A **transformation** gets code from a **code source** and runs it on Spark Connect,
writing Iceberg tables and views into the catalogs of its Ternakdata project. Its **kind**
says what the code is:

| Kind | Code | Catalogs of a run |
|---|---|---|
| `dbt` | A [dbt](https://docs.getdbt.com) project | Every active catalog of the project: writes its own, reads the others |
| `python` | A `.py` file, with the files beside it ([Python](#python)) | Writes its own and those it names to write; reads those it names to read |

| Code source | Runs take |
|---|---|
| `git` | The latest commit of a branch or tag of a Git repository |
| `workspace` | The **version** an owner published last from a folder of the project's shared [workspace](./workspaces.md), never the files as they are now |

## Configuring a transformation

| Field | Description |
|---|---|
| `kind` | `dbt` or `python` |
| `settings` | Of the kind. dbt: `project_dir`, the folder that holds `dbt_project.yml` (empty for the root). Python: see [Python](#python) |
| `code` | Where the code is, with its own `kind`. `git`: `url`, `ref` (branch or tag, default `main`) and `username` (for a token; default `x-access-token`). `workspace`: `folder` of the shared workspace (empty for its top) and `main`, the file it runs, relative to the folder: for dbt, the project's `dbt_project.yml` (`<project_dir>/dbt_project.yml`); for Python, the settings' `main` |
| `code_secret` | The code source's secret, such as a Git access token for a private repository. Encrypted at rest and write-only. A new `code.url` removes it. `workspace` takes none |
| `catalog` | The catalog it writes to, and Spark's default (`spark.sql.defaultCatalog`) |
| `namespace` | The default Iceberg namespace: of dbt models that do not set `+schema`, and of tables a Python file names without one |

Git URLs are `https://` (or `http://`). A run fetches the repository (and dbt packages)
online, then runs without the internet ([Run containers](./architecture.md#run-containers)).
Creating or changing a transformation refuses a catalog that is not active.
`GET /api/v1/transformation-kinds` and
`GET /api/v1/code-sources` give the JSON Schemas of each kind's settings and run requests
and each code source's settings; the console builds its forms from them.

## Publishing workspace code

An owner **publishes** the code's folder: its files as saved become the transformation's
next **version**, numbered 1, 2, … Versions are kept. A run takes the latest one when it
starts and records its number (`code_version`); editing the files changes no run until
the next publish. Until a first version, the transformation cannot run: **Run** is off,
and the API refuses with `400` (`422` to the orchestrator for a run already queued).

A `requirements.txt` in the folder is resolved at publish, and its packages are installed
for the version's runs ([Packages](./workspaces.md#packages)). The version runs once they
are: until then **Run** is off, and the API refuses with `409` (`400` if they could not be
installed).

| Method and path, under `/api/v1/projects/{project}/transformations/{slug}` | Does |
|---|---|
| `GET /changes` | The paths `added`, `changed` and `removed` since the latest version, `location_changed` if the folder or main file moved, and `environment_failed` if its packages could not be installed |
| `POST /versions` | Publish, for owners. `400` without the main file or when `requirements.txt` cannot be resolved, `413` past 50 MiB, `409` when nothing changed or `requirements.txt` changed while it was resolved |
| `GET /versions` | The versions, the latest first, each with its `environment`'s status |
| `GET /versions/{number}` | One version, with its files' paths, hashes and sizes, and its environment's lockfile and build log |

A version keeps its files' content: deleting them from the workspace does not change it.
In the console, **Publish** is on the transformation's page and in the workspace editor
of its main file, and lists the changes first; **Versions** lists what was published.

## How a dbt run executes

1. Gets the code into an isolated temporary folder: a `git` run clones
   `--depth 1 --branch <ref>` of the repository and records the commit in the run's
   result; a `workspace` run writes the files of its version, which come in its spec.
2. Opens a Spark Connect session configured with **every active catalog** of the project,
   setting the transformation's catalog as `spark.sql.defaultCatalog`. Models also read the
   files of the catalogs' volumes, and write those of the target catalog, by
   `volume://` path ([From Spark](./volumes.md#from-spark)).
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

## dbt run parameters

When clicking **Run** (or **Run full refresh** in the **⋯** menu) or configuring a
[job](./jobs-and-runs.md), you can customize:

| Parameter | Default | Description |
|---|---|---|
| `command` | `build` | `build` (models, tests, seeds, snapshots in DAG order), `run` (models only) or `test` (tests only) |
| `select` | `[]` | dbt node selectors, one per entry (`fct_daily_sales`, `+fct_daily_sales`, `tag:nightly`, `path:models/marts`). Empty runs all nodes |
| `exclude` | `[]` | dbt node selectors to skip |
| `full_refresh` | `false` | Rebuilds incremental models from scratch (applies to `build` and `run`) |

## Python

A `python` transformation runs one `.py` file, its **main file**, with the files beside it.
The [Python runner](https://github.com/moez-rd/ternakdata/tree/main/runners/python) runs
it. Example: [Python Shop](/examples/python-shop).

| Setting | Description |
|---|---|
| `main` | The file it runs, from the code's top (default `main.py`). With workspace code, the same as `code.main` |
| `reads` | Other catalogs of the project it reads |
| `writes` | Other catalogs it writes and reads. A catalog is in at most one of the two |
| `parameters` | Up to 20 `{name, type, default, description}`: what each run may set ([Parameters](#parameters)) |

### What the code gets

```python
from ternakdata import parameters, spark

day = parameters["day"]  # a datetime.date
orders = spark.table("raw.shop.orders").where(f"to_date(ordered_at) = '{day}'")
orders.writeTo("daily_orders").createOrReplace()  # <catalog>.<namespace>.daily_orders
```

| Name | What |
|---|---|
| `ternakdata.spark` | A Spark Connect session of the run's own, started on first use, on the run's catalogs. A table without a catalog is in the transformation's `catalog`; without a namespace, in its `namespace`, which Spark's start creates |
| `ternakdata.parameters` | The run's parameters, read-only: `str`, `int`, `float`, `bool` or `datetime.date` |
| `volume://…` paths | Files of the catalogs' volumes, in Spark ([From Spark](./volumes.md#from-spark)) and in pandas or any fsspec library: `pd.read_csv("volume://raw/shop/landing/orders.csv")` |

- **Catalogs**: its own and `writes` with a writer run token, `reads` with a reader one, and
  no other. Writing a catalog it only reads fails, in Spark and for volumes.
- **Packages**: pandas, pyarrow and `pyspark-client` always; a workspace version's
  `requirements.txt` too ([Packages](./workspaces.md#packages)). Spark's Python workers,
  which run UDFs (`udf`, `pandas_udf`, `mapInPandas`), run in the run container with the
  same packages and `sys.path`, so a UDF may come from a module beside the main file.
- **Spark session**: Spark starts when the code first reads `ternakdata.spark`;
  `SparkSession.builder.getOrCreate()` finds it from then on. A UDF type written as text
  (`udf(f, "string")`) needs that session, which a worker importing the module lacks: in a
  module, write it as a type (`StringType()`).
- **Network**: the control plane, Lakekeeper and RustFS; never the internet
  ([Run containers](./architecture.md#run-containers)).

### Parameters

| Type | In a run request | In the code |
|---|---|---|
| `string` | `"text"` | `str` |
| `integer` | `7` | `int` |
| `number` | `0.5` or `2` | `float` |
| `boolean` | `true` | `bool` |
| `date` | `"2026-12-31"` | `datetime.date` |

A default is text that fits its type (`"100"`, `"false"`, `"2026-01-01"`); without one, the
parameter is required. A run request is `{"parameters": {"day": "2026-12-31"}}` (a
`PythonRunRequest`): unknown names, missing required values and values of the wrong type are
refused with `400`. In the console, **Run** uses the defaults, and asks for values when a
parameter has none; **⋯** → **Run with parameters…** always asks. A
[job](./jobs-and-runs.md#jobs) sets them for each of its runs.

### How a Python run executes

1. Gets the code as a dbt run does, then goes offline.
2. Runs the main file in a process of its own, in the code's top folder, as
   `python <main>` would, with the main file's folder first on `sys.path`. That process
   never gets the code source's secret.
3. Starts Spark Connect in the run container the first time the code uses `spark`.
4. Succeeds when the file ends or calls `sys.exit(0)`. Otherwise it fails with the
   exception's type and first line, or the exit code; the run's log has the traceback and
   what the code printed.
