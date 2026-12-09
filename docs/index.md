# Ternakdata

Ternakdata is a self-hosted lakehouse. It copies data from operational databases and REST
APIs into [Apache Iceberg](https://iceberg.apache.org) tables, transforms them with
[dbt](https://docs.getdbt.com) on Spark, schedules and chains runs, and serves the results
to people, applications and AI agents.

::: warning Project status: unstable
Ternakdata is under active development. APIs, configuration and database schemas may make
breaking changes at any time.
:::

![Components and how they connect](./images/system.svg)

## What it does

| Step | How | Guide |
|---|---|---|
| **Organize** | Group work into projects, each with its own Iceberg catalogs, namespaces, tables and members | [Projects & Catalogs](./projects-and-catalogs.md) |
| **Ingest** | Copy PostgreSQL tables and REST API resources into Iceberg with dlt (`replace`, `append`, `merge`) | [Connections & Pipelines](./connections-and-pipelines.md) |
| **Transform** | Run a dbt project from Git on Spark Connect to build staging views, marts and tests | [Transformations](./transformations.md) |
| **Automate** | Trigger pipelines and transformations on cron schedules or after upstream runs succeed, with retries | [Jobs & Runs](./jobs-and-runs.md) |
| **Query & Share** | Run Spark SQL in the console, or publish parameterized SQL as JSON/CSV endpoints for external consumers | [Queries & Data Endpoints](./queries-and-endpoints.md) |
| **Connect AI & Apps** | Give apps and AI agents scoped service account tokens (`tdk_…` or OIDC) for the REST API and `/mcp` | [AI Agents & MCP](./agents-and-mcp.md) |

## Start here

- **[Quickstart](./quickstart.md)** — start the stack on your machine and load, transform,
  query and share an example dataset end to end.
- **[Authentication & Users](./authentication.md)** — connect an OpenID Connect identity
  provider and register users.
- **[Configuration](./configuration.md)** — environment variables for Docker Compose, the
  control plane and the orchestrator.
- **[REST API](./rest-api.md)** and **[Architecture](./ARCHITECTURE.md)** — HTTP endpoints
  and how the components fit together.
