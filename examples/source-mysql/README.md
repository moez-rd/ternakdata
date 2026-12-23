# Example: a MySQL source

A stand-in shop database on MySQL 8.4 for testing ingestions and incremental merges.

The ingestion's service account needs a [grant](../../docs/projects-and-catalogs.md#grants): `write` on the namespace it loads into, which the form offers.

See [MySQL Source](../../docs/examples/source-mysql.md) for setup and usage instructions.
