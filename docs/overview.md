# Overview

Ternakdata is a self-hosted lakehouse. It copies data from operational databases and REST
APIs into [Apache Iceberg](https://iceberg.apache.org) tables, transforms them with
[dbt](https://docs.getdbt.com) on Spark, runs your Python files and notebooks, schedules and
chains runs, and serves the results to people, applications and AI agents.

:::warning[Project status: unstable]
Ternakdata is under active development. APIs, configuration and database schemas may make
breaking changes at any time.
:::

![Components and how they connect](./images/system.svg)

## What it does

| Step | How | Guide |
|---|---|---|
| **Organize** | Group work into projects, each with its own Iceberg catalogs, namespaces, tables and members | [Projects & Catalogs](./projects-and-catalogs.md) |
| **Ingest** | Copy PostgreSQL and MySQL / MariaDB tables and REST API resources into Iceberg with dlt (`replace`, `append`, `merge`) | [Connections & Ingestions](./ingestion.md) |
| **Transform** | Run a dbt project from Git or a workspace on Spark Connect to build staging views, marts and tests | [Transformations](./transformations.md) |
| **Automate** | Run ingestions, transformations, and Python files and notebooks of your own, on cron schedules or after upstream runs succeed, with retries | [Jobs & Runs](./jobs-and-runs.md) |
| **Query** | Run Spark SQL in the console's SQL editor | [SQL editor](./sql-editor.md) |
| **Share** | Give consumers parameterized SQL as JSON/CSV query endpoints, in collections | [Data sharing](./data-sharing.md) |
| **Connect AI & Apps** | AI agents sign in to `/mcp` as their person; apps and jobs use service account tokens (`tdk_…`) for the REST API and `/mcp` | [AI Agents & MCP](./agents-and-mcp.md) |

## Where work belongs

| Page | For | What writes the tables |
|---|---|---|
| **[Ingestions](./ingestion.md)** | Loading data from outside, or files of a volume, with a connector or with Python code that yields the rows | The platform, with dlt |
| **[Transformations](./transformations.md)** | Building tables from tables, with dbt | dbt |
| **[Jobs](./jobs-and-runs.md)** | Schedules of the two above, and any other work in a [Python file or notebook](./scripts.md): reports, checks, exports, maintenance, tables of your own | The code itself, if it writes any |

## Start here

- **[Quickstart](./quickstart.md)** — start the stack on your machine, ingest a database,
  query it with Spark SQL and share a query endpoint.
- **[Authentication & Users](./authentication.md)** — connect an OpenID Connect identity
  provider and register users.
- **[Configuration](./configuration.md)** — environment variables in `.env`.
- **[REST API](./rest-api.md)** and **[Architecture](./architecture.md)** — HTTP endpoints
  and how the components fit together.
