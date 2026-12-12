<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/public/brand/logo-dark.svg">
    <img alt="Ternakdata" src="docs/public/brand/logo.svg" height="48">
  </picture>
</h1>

[![License](https://img.shields.io/github/license/moez-rd/ternakdata)](LICENSE) [![Status: unstable](https://img.shields.io/badge/status-unstable-orange)](CONTRIBUTING.md) [![Lakehouse: Iceberg · Spark 4.1](https://img.shields.io/badge/lakehouse-Iceberg_%C2%B7_Spark_4.1-blue)](docs/architecture.md#components) [![Built with: Python 3.15 · Rust · React 19](https://img.shields.io/badge/built_with-Python_3.15_%C2%B7_Rust_%C2%B7_React_19-informational)](docs/architecture.md#components)

A self-hosted lakehouse. It copies data from your databases and APIs into Apache
Iceberg, transforms it with dbt, runs both on schedules, and shares the results with
people, apps and AI agents.

- **Ingestions** copy PostgreSQL and MySQL / MariaDB tables and REST API resources into Iceberg (dlt).
- **Transformations** run a dbt project from Git on Spark.
- **Jobs** run them on a schedule, after each other, with retries.
- **Query** any table with Spark SQL, in the console or the API.
- **Data sharing** gives others shares of query endpoints with parameters to call (JSON or CSV).
- **MCP server** lets AI agents explore, query and call the endpoints of shares.
- **Logins** come from your own OIDC identity provider. Only registered users get in.
- **Service accounts** let apps and jobs call the API and MCP server with their own tokens.

Status: unstable, with breaking changes at any time. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Run it

Needs Docker (plus [Bun](https://bun.sh) if using `bun run`).

```sh
sh scripts/setup-env.sh        # creates .env and its secrets (Windows: powershell -File scripts/setup-env.ps1)
docker compose up -d           # PostgreSQL, OpenFGA, Lakekeeper, RustFS, Spark Connect, control plane (+ console), orchestrator
```

Open <http://localhost:8000/console/>. Without an identity provider, login is off and everyone acts as an admin. To try one,
and some data to work with:

- [examples/idp-keycloak](examples/idp-keycloak): logins with Keycloak, and service accounts.
- [examples/source-postgres](examples/source-postgres): a shop database to copy, and a query endpoint.
- [examples/source-mysql](examples/source-mysql): the same shop on MySQL.
- [examples/source-rest-api](examples/source-rest-api): a shop's REST API to copy.
- [examples/dbt-shop](examples/dbt-shop): a dbt project for that shop.

## Learn more

- [Documentation](https://moez-rd.github.io/ternakdata/) ([source](docs/)): quickstart, guides, administration and REST API reference.
- [docs/architecture.md](docs/architecture.md): the parts, the data hierarchy, runs, access.
- [CONTRIBUTING.md](CONTRIBUTING.md): rules for changing the code.

## License

[Apache License 2.0](LICENSE).
