# Query

Ternakdata runs all analytical SQL through **Spark Connect** (Apache Spark 4.1 with Iceberg
SQL extensions). Project members run ad-hoc queries on the project's catalogs. To give
a query to others, see [Data sharing](./data-sharing.md).

Open **Query** inside a project, or call `POST /api/v1/projects/{project}/query`, or
use the MCP tool `run_query`:

- **Read-only single statement**: Accepts one `SELECT` or `WITH … SELECT` query. DDL/DML
  statements (`CREATE`, `INSERT`, `DROP`, …) and multi-statement batches are rejected.
  Lakekeeper enforces it as well: the session reads each catalog as its
  [catalog reader](./authentication.md#catalog-grants), which may not write.
- **Full table names**: Always reference tables as `catalog.namespace.table` (for example
  `lab.shop_mart.fct_daily_sales`), using any active catalog of the current project.
- **Row cap & timeout**: Returns up to `max_rows` rows (1–10,000; default `1,000` in the
  API, `100` in MCP), with `truncated: true` if more rows matched, and stops queries that
  exceed `QUERY_TIMEOUT` (default 2 minutes).
