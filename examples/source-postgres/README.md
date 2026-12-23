# Example: a PostgreSQL source

A stand-in shop database on PostgreSQL 17 for testing ingestions, incremental merges and query endpoints.

The ingestion's service account needs a [grant](../../docs/projects-and-catalogs.md#grants): `write` on the namespace it loads into, which the form offers; that of the example query endpoint, `read`.

See [PostgreSQL Source](../../docs/examples/source-postgres.md) for setup and usage instructions.
