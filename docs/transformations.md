# Transformations

A **transformation** gets code from a **code source** and runs it on Spark Connect,
writing Iceberg tables and views into the catalogs of its Ternakdata project. Its **kind**
says what the code is:

| Kind | Code |
|---|---|
| `dbt` | A [dbt](https://docs.getdbt.com) project |
| `python` | A `.py` file, with the files beside it ([Python](#python)) |
| `notebook` | A notebook (`.ipynb`), with the files beside it ([Notebooks](#notebooks)) |

Its code reaches what its [run-as account](./jobs-and-runs.md#run-as-account) has a
[grant](./projects-and-catalogs.md#grants) on, in the project's active catalogs.

| Code source | Runs take |
|---|---|
| `git` | The latest commit of a branch or tag of a Git repository |
| `workspace` | The **version** published last from a folder of a shared [workspace](./workspaces.md) of the project, never the files as they are now |

## Configuring a transformation

| Field | Description |
|---|---|
| `kind` | `dbt`, `python` or `notebook` |
| `settings` | Of the kind. dbt: `project_dir`, the folder that holds `dbt_project.yml` (empty for the root). Python and notebook: see [Python](#python) |
| `code` | Where the code is, with its own `kind`. `git`: `url`, `ref` (branch or tag, default `main`) and `username` (for a token; default `x-access-token`). `workspace`: `workspace_id` (a shared one's), its `folder` (empty for its top) and `main`, the file it runs, relative to the folder: for dbt, the project's `dbt_project.yml` (`<project_dir>/dbt_project.yml`); for Python and notebooks, the settings' `main` |
| `code_secret` | The code source's secret, such as a Git access token for a private repository. Encrypted at rest and write-only. A new `code.url` removes it. `workspace` takes none |
| `catalog` | The catalog it writes to when its code names none: Spark's default (`spark.sql.defaultCatalog`) |
| `namespace` | The default Iceberg namespace: of dbt models that do not set `+schema`, and of tables Python code names without one |
| `run_as_id` | The service account its runs run as ([Run-as account](./jobs-and-runs.md#run-as-account)) |

Git URLs are `https://` (or `http://`). A run fetches the repository (and dbt packages)
online, then runs without the internet ([Run containers](./architecture.md#run-containers)).
Creating or changing a transformation refuses a catalog that is not active.
`GET /api/v1/transformation-kinds` and
`GET /api/v1/code-sources` give the JSON Schemas of each kind's settings and run requests
and each code source's settings; the console builds its forms from them.

**Edit**, on the transformation's page (owners), changes all of it but its kind and code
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
[Python ingestions](./ingestion.md#python-ingestions) publish their code the same way.

## How a dbt run executes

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
| `main` | The file it runs, from the code's top (default `main.py`). With workspace code, the same as `code.main`, and runs keep running the published version's file until the next publish. A run records its file in `main_file` |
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
| `ternakdata.spark` | A Spark Connect session of the run's own, started on first use, on the run's catalogs. A table without a catalog is in the transformation's `catalog`; without a namespace, in its `namespace` |
| `ternakdata.parameters` | The run's parameters, read-only: `str`, `int`, `float`, `bool` or `datetime.date` |
| `volume://…` paths | Files of the catalogs' volumes, in Spark ([From Spark](./volumes.md#from-spark)) and in pandas or any fsspec library: `pd.read_csv("volume://raw/shop/landing/orders.csv")` |

- **Catalogs**: those of the project that are active when the run starts, for Spark and
  `volume://` paths alike.
- **New namespaces**: a run creates none, the default one included. Code that writes to one
  that may not exist creates it first, which takes `write` on the catalog when it is new:
  `spark.sql("CREATE NAMESPACE IF NOT EXISTS mart.shop_daily")`. A `write`
  [grant](./projects-and-catalogs.md#grants) on a namespace creates it too.
- **`spark_catalog`**: Spark's own catalog holds no tables. They would be lost with the
  run's container, so making one there fails.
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
parameter has none; **⋯** → **Run with parameters…** always asks. Giving
values needs [use permission](./jobs-and-runs.md#use-permission). A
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

## Notebooks

A `notebook` transformation runs a notebook (`.ipynb`, nbformat 4) as its main file: its
cells, in order, on an IPython kernel of the Python runner. Its settings are those of
[Python](#python), with `main` a notebook (default `main.ipynb`), and so are its
packages, network and run requests. Example: `daily_report.ipynb` in
[Python Shop](/examples/python-shop).

| | In a notebook's run |
|---|---|
| Parameters | A cell after the one tagged `parameters` (as papermill does; first when no cell is tagged) sets each as a variable: `day = _date(2026, 12, 19)`. `ternakdata.parameters` has them too |
| SQL cells | A cell the editor marks as SQL runs on `ternakdata.spark` and shows its rows as a [table](#run-outputs) |
| DataFrames | A pandas or Spark DataFrame that a cell shows is a [table](#run-outputs) too. Showing a Spark DataFrame runs its query |
| Folder | Cells run in the notebook's folder, which is first on `sys.path`, as in Jupyter |
| Kernel | The runner's own, whatever kernel the notebook names |
| Log | What cells print, and which cell runs, as it happens |
| Output | The executed notebook, with what each cell showed, also when a cell fails: up to that cell |

A run fails at the first cell that raises, with that cell's number and error
(`Cell [4] of daily.ipynb failed: ZeroDivisionError: division by zero`), and when its
output cannot be kept.

### Run outputs

A notebook's run keeps the executed notebook as its **output**, at most 20 MB, whatever
file the transformation runs later. The console shows it on the run's **Output** tab:

| A cell shows | The Output tab has |
|---|---|
| A query's rows, a pandas or Spark DataFrame | A grid with column types and statistics, as in the SQL editor: the first 1,000 rows, or fewer when they take over 2 MB |
| A statement without rows, such as `create table` | "Done", with the time it took |
| Printed text | The text; over 12 lines, folded |
| stderr | The text, on yellow |
| An error | Its name and message, with the traceback folded. The cells after it are marked "Not run" |
| A value, such as a dict or JSON | Colored text |
| Markdown | Formatted text |
| An image | An `<img>` on white, so an SVG runs no script |
| Other HTML and JavaScript, such as an interactive chart | A frame sandboxed to an origin of its own (`sandbox="allow-scripts"`): its scripts run, but reach nothing of the console, its storage or its cookies, and open nothing |
| Anything else | Its plain text, or that the console cannot show it |

`GET /api/v1/projects/{project}/runs/{run}/output` gives the notebook to those who see the
[run's details](./jobs-and-runs.md#run-details), as a file
to save (`Content-Disposition: attachment`, `Content-Security-Policy: sandbox`), or `404`
when the run kept none.

The runner sends it to the control plane (`PUT /run-outputs/v1/output`) with the run token,
which says whose output it is, while the run runs. Outputs are kept in RustFS bucket
`ternakdata-run-outputs`, under `<transformation id>/<run id>/`, apart from the catalogs'
buckets, so moving a transformation to another catalog keeps them. They are deleted with
their transformation or its catalog.

### How a notebook's run executes

1. Gets the code as a dbt run does, then goes offline.
2. Starts a process of its own, as for a `.py` file, which adds the parameters cell and
   runs the cells with nbclient on a kernel in the run container. Neither gets the code
   source's secret. Each kernel renews the run token from its start.
3. Starts Spark Connect in the run container the first time a cell uses `spark`.
4. Keeps the executed notebook, then succeeds, or fails at the cell that raised.
