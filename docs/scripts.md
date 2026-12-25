# Python Files & Notebooks

A [job](./jobs-and-runs.md#scripts) can run a Python file (`.py`) or a notebook (`.ipynb`) of its
own: its **script**. This page says what the code gets and how it runs, by the
[Python runner](https://github.com/moez-rd/ternakdata/tree/main/runners/python).
[Python Shop](/examples/python-shop) is an example of both.

## What the code gets

```python
from ternakdata import parameters, spark

day = parameters["day"]  # a datetime.date
orders = spark.table("raw.shop.orders").where(f"to_date(ordered_at) = '{day}'")
orders.writeTo("mart.sales.daily_orders").createOrReplace()
```

| Name | What |
|---|---|
| `ternakdata.spark` | A Spark Connect session of the run's own, started on first use, on the run's catalogs |
| `ternakdata.parameters` | The run's [parameters](#parameters), read-only |
| `volume://…` paths | Files of the catalogs' volumes, in Spark ([From Spark](./volumes.md#from-spark)) and in pandas or any fsspec library: `pd.read_csv("volume://raw/shop/landing/orders.csv")` |

- **Catalogs**: those of the project that are active when the run starts, for Spark and
  `volume://` paths alike. The [run-as account](./jobs-and-runs.md#run-as-account)'s grants
  decide what it reaches in them.
- **Default catalog and namespace**: where a table that the code names without them is, as
  `daily_orders`. Without a default, the code names tables in full.
- **New namespaces**: a run creates none, the default one included. Code that writes to one
  that may not exist creates it first, which takes `write` on the catalog when it is new:
  `spark.sql("CREATE NAMESPACE IF NOT EXISTS mart.shop_daily")`. A `write`
  [grant](./projects-and-catalogs.md#grants) on a namespace creates it too.
- **`spark_catalog`**: Spark's own catalog holds no tables. They would be lost with the
  run's container, so making one there fails.
- **Packages**: pandas, pyarrow and `pyspark-client` always; a workspace version's
  `requirements.txt` too ([Packages](./workspaces.md#packages)). Spark's Python workers,
  which run UDFs (`udf`, `pandas_udf`, `mapInPandas`), run in the run container with the
  same packages and `sys.path`, so a UDF may come from a module beside the file.
- **Spark session**: Spark starts when the code first reads `ternakdata.spark`;
  `SparkSession.builder.getOrCreate()` finds it from then on. A UDF type written as text
  (`udf(f, "string")`) needs that session, which a worker importing the module lacks: in a
  module, write it as a type (`StringType()`).
- **Network**: the control plane, Lakekeeper and RustFS; never the internet
  ([Run containers](./architecture.md#run-containers)).

### Dropping a table

`DROP TABLE lab.sales.orders` removes the table at once. Lakekeeper then deletes its files, all
that is under the table's location: it looks for dropped tables every 10 seconds, and a large
table takes longer. Nothing brings the table back but a [backup](./backup.md).

| Statement | What it does |
|---|---|
| `DROP TABLE … PURGE` | The same as without `PURGE` |
| `DROP TABLE` of a table with `gc.enabled=false` | The same: its files are deleted too. With `PURGE` it is refused, and the table stays |

This holds in a Python file, a notebook and a [transformation](./transformations.md).

### Parameters

Each has a value in the job, of its type:

| Type | In the API | In the code |
|---|---|---|
| `string` | `"text"` | `str` |
| `integer` | `7` | `int` |
| `number` | `0.5` or `2` | `float` |
| `boolean` | `true` | `bool` |
| `date` | `"2026-12-31"` | `datetime.date` |

## How a Python file runs

1. The run gets the code: the files of the published version, or the latest commit from Git.
   Then it goes offline.
2. The file runs in a process of its own, in the code's top folder, as `python <file>` would,
   with the file's folder first on `sys.path`. That process never gets the token of a private
   repository.
3. Spark Connect starts in the run container the first time the code uses `spark`.
4. The run succeeds when the file ends or calls `sys.exit(0)`. Otherwise it fails with the
   exception's type and first line, or the exit code; its log has the traceback and what the code
   printed.

## Notebooks

A notebook (nbformat 4) runs its cells in order, on an IPython kernel. Its packages, network and
process are those of a Python file.

| | In a notebook's run |
|---|---|
| Parameters | A cell after the one tagged `parameters` (as papermill does; first when no cell is tagged) sets each as a variable: `day = _date(2026, 12, 19)`. `ternakdata.parameters` has them too |
| SQL cells | A cell the editor marks as SQL runs on `ternakdata.spark` and shows its rows as a [table](#run-outputs) |
| DataFrames | A pandas or Spark DataFrame that a cell shows is a [table](#run-outputs) too. Showing a Spark DataFrame runs its query |
| Folder | Cells run in the notebook's folder, which is first on `sys.path`, as in Jupyter |
| Kernel | The runner's own, whatever kernel the notebook names. It renews the run token from its start |
| Log | What cells print, and which cell runs, as it happens |
| Output | The executed notebook, with what each cell showed, also when a cell fails: up to that cell |

A run fails at the first cell that raises, with that cell's number and error
(`Cell [4] of daily.ipynb failed: ZeroDivisionError: division by zero`), and when its
output cannot be kept.

### Run outputs

A notebook's run keeps the executed notebook as its **output**, at most 20 MB, whatever
file the job runs later. The console shows it on the run's **Output** tab:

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
`ternakdata-run-outputs`, under `<job id>/<run id>/`, apart from the catalogs' buckets, and are
deleted with their job.
