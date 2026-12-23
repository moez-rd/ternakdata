# SQL editor

Ternakdata runs all analytical SQL through **Spark Connect** (Apache Spark 4.1 with Iceberg
SQL extensions). Project members run ad-hoc queries on the project's tables that
[they may read](./projects-and-catalogs.md#grants). To give a query to others,
see [Data sharing](./data-sharing.md).

Open **SQL editor** inside a project, or call `POST /api/v1/projects/{project}/query`, or
use the MCP tool `run_query`:

- **Read-only single statement**: Accepts one `SELECT` or `WITH … SELECT` query. DDL/DML
  statements (`CREATE`, `INSERT`, `DROP`, …) and multi-statement batches are rejected.
  Lakekeeper enforces it as well: the session signs in as you, with
  [read access only](./authentication.md#catalog-grants).
- **Full table names**: Always reference tables as `catalog.namespace.table` (for example
  `lab.shop_mart.fct_daily_sales`), in active catalogs of the current project. One that does
  not exist and one you may not read give the same error.
- **Files of volumes**: Read by path as ``<format>.`volume://…` ``, for example
  ``SELECT path, length FROM binaryFile.`volume://lab/shop_raw/landing/` ``
  ([From Spark](./volumes.md#from-spark)). No other path is read.
- **Row cap & timeout**: Returns up to `max_rows` rows (1–10,000; default `1,000` in the
  API, `100` in MCP), with `truncated: true` if more rows matched, and stops queries that
  exceed `QUERY_TIMEOUT` (default 2 minutes).

## In the console

| Part | What it does |
|---|---|
| **Catalog** panel | The catalogs, namespaces and tables [you may read](./projects-and-catalogs.md#grants); open a table to see its columns and types. `>>` on a table or a column [puts its name in the query](./workspaces.md#names-from-the-catalog). A table's ⋯ also has **Query** (puts `SELECT * … LIMIT 100` in the editor), **Copy name** and **Open in Catalog** |
| **Run** | Runs the SQL; `Ctrl+Enter` (`⌘Enter` on a Mac) too. The row limit beside it is 100, 1,000 or 10,000 |
| Results | Status, row count, duration and the rows. **Download CSV** saves the rows shown |
| **Save to workspace** | Saves the SQL as a `.sql` file in your built-in private [workspace](./workspaces.md), in the folder you name |

The SQL you write stays in the editor, per project, until the browser tab closes.
