# Ternakdata

A self-hosted lakehouse. It copies tables from your databases into Apache Iceberg,
transforms them with dbt, runs both on schedules, and shares the results with people,
apps and AI agents.

- **Pipelines** copy PostgreSQL tables into Iceberg (dlt).
- **Transformations** run a dbt project from Git on Spark.
- **Jobs** run them on a schedule, after each other, with retries.
- **Query** any table with Spark SQL, in the console or the API.
- **Data endpoints** publish a query with parameters for others to call (JSON or CSV).
- **MCP server** lets AI agents explore, query and call endpoints.
- **Logins** come from your own OIDC identity provider. Only registered users get in.

Status: unstable, with breaking changes at any time. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Run it

Needs Docker, [Bun](https://bun.sh), [uv](https://docs.astral.sh/uv/), Rust and Git.

```sh
bun install
bun run setup-env              # creates the .env files and their secrets
docker compose up -d           # PostgreSQL, Lakekeeper, RustFS, Spark Connect
bun run control-plane:migrate
bun run control-plane:dev      # API at http://localhost:8000
bun run orchestrator:dev       # runs pipelines and transformations
bun run console:dev            # console at http://localhost:5173/console/
```

Without an identity provider, login is off and everyone acts as an admin. To try one,
and some data to work with:

- [examples/idp-keycloak](examples/idp-keycloak): logins with Keycloak, and agents.
- [examples/source-postgres](examples/source-postgres): a shop database to copy, and a data endpoint.
- [examples/dbt-shop](examples/dbt-shop): a dbt project for that shop.

## Learn more

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): the parts, the data hierarchy, runs, access.
- [CONTRIBUTING.md](CONTRIBUTING.md): rules for changing the code.

## License

[Apache License 2.0](LICENSE).
