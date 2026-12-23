# Python runner

Runs one `.py` file or notebook (`.ipynb`), from a Git repository or a published workspace
version, with a Spark of the run's own. Scripts, and Python and notebook transformations, run
with it.

One process runs one run, in a [run container](../../docs/architecture.md#run-containers)
of the runner image ([`../Dockerfile`](../Dockerfile)), as the [dbt runner](../dbt) does:
the spec (JSON) on stdin, one line of result on stdout, the log on stderr.

```sh
uv --directory runners/python run python-runner < spec.json
```

## How a run goes

1. The code: `git clone --depth 1 --branch <ref>`, or the version's files.
2. With `--offline-after-fetch` (as the orchestrator starts it): `{"event": "fetched"}` on
   stdout, then a wait until the container is off the internet. None of the code runs
   before.
3. The main file runs in a process of its own (`src/python_runner/execute.py`), as
   `python <main file>` would, in the code's top folder. That process never gets the
   spec, so a Git token never reaches the code: it gets the run's context (catalogs, run
   token, parameters) in a file named by `TERNAKDATA_RUN_CONTEXT`. A notebook runs there
   with nbclient instead ([Notebooks](#notebooks)).
4. The first time the code asks for `spark`, a Spark Connect server starts in the
   container (`src/python_runner/local_spark.py`), on `127.0.0.1:15002` only, with half
   the container's memory. Its Python workers, which run UDFs, run the runner's Python.
5. One line of result on stdout: succeeded, or why not (the code's exception, or its exit
   code), and the commit for Git code.

## Notebooks

`src/python_runner/notebook.py` runs a notebook in the process of step 3:

| Step | What |
|---|---|
| Parameters | A cell tagged `injected-parameters` after the cell tagged `parameters` (or first), setting each parameter as a variable |
| Cells | nbclient runs them in order on the runner's `python3` kernel (ipykernel), in the notebook's folder, over sockets in the run's folder. IPython's and Jupyter's folders are in the run's folder too |
| SQL cells | A code cell with `metadata.language` `sql` is sent as `show_sql(<statement>)`, which runs it on `ternakdata.spark` and shows its rows as a table; the kept notebook has the SQL |
| Tables | `src/python_runner/tables.py` adds the output `application/vnd.ternakdata.table+json` (`columns`, `rows`, `truncated`) to each pandas and Spark DataFrame a cell shows, beside the HTML and text other tools read: at most 1,000 rows and 2 MB. The console shows it as a grid |
| Token | Each kernel renews the run token from its start (`exec_lines` in its IPython profile) |
| Log | What cells print to stdout and stderr, and `cell n of m` |
| Output | The executed notebook, PUT to the spec's `output_uri` with the run token, also after a failing cell. Over 20 MB, or refused, it fails the run |

## What the code gets

```python
from ternakdata import parameters, spark

day = parameters["day"]
orders = spark.table("raw.shop.orders").where(f"order_date = '{day}'")
orders.writeTo("lab.analytics.daily_orders").createOrReplace()
```

| Name | What |
|---|---|
| `spark` | A Spark Connect session on every active catalog of the project, of which the run-as account's grants open some. [Which one a table named without a catalog is in](#default-catalog) |
| `parameters` | Every parameter of the run, given or by default: `str`, `int`, `float`, `bool`, or `datetime.date` for a date |
| `volume://<catalog>/<namespace>/<volume>/<path>` | Files of the catalogs' volumes, in Spark and through fsspec: `pd.read_csv("volume://…")` |

### Default catalog

The spec names a default catalog and namespace, or neither, and its list of catalogs may be
empty.

| A table named | With a default | Without |
|---|---|---|
| `orders`, `sales.orders` | In the default catalog | Refused: `write orders with its catalog, as catalog.namespace.table` |
| `prd.sales.orders`, a catalog the run lacks | Not found | Refused: `This session has no catalog prd` |
| `spark_catalog.default.orders` | Refused | Refused |

- The runner creates no namespace. Code that writes to a new one creates it.
- [`spark-catalog`](../spark-catalog), a catalog without tables, does the refusing. The Spark
  server has it as `spark_catalog` and as its default catalog `no-default`, so every session
  the code makes has both; the run's session sets the spec's default over it.
- Temporary views, `MERGE` from one, `CALL`, `USE`, listing tables and `volume://` paths work
  without a default.

### Around the code

- `sys.path`: the main file's folder, then the version's packages (`requirements.txt`,
  mounted at `/environment`), then the runner's own: `pyspark-client`, pandas, pyarrow,
  s3fs, requests, ipykernel. The version's packages come first, so they may replace the runner's;
  keep `pyspark-client` at the runner's version.
- Spark and `volume://` paths sign in to all catalogs with the one run token, renewed while
  the run lasts.
- The run reaches the control plane, Lakekeeper and RustFS, never the internet.
- Spark's Python workers inherit `PYTHONPATH`, so a UDF's module imports there too. A UDF
  type written as text (`"string"`) needs a session, which a worker importing the module
  has not: in a module, write it as a type (`StringType()`).

## Run spec

`src/python_runner/spec.py` (`RunSpec`) is the contract. `python-runner --print-schema`
prints its JSON Schema, committed as `spec.schema.json` (the tests fail when it is stale);
the control plane's tests check its specs against it.

## Develop

```sh
bun run python-runner:test    # uv --directory runners/python run pytest
bun run python-runner:check   # ruff and ty
```
