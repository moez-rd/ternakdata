# Example: an S3 source

A stand-in bucket of a shop's files (invoices as PDFs, a catalog, product photos) on its own RustFS, for testing S3-compatible connections.

The ingestion's service account needs a [grant](../../docs/projects-and-catalogs.md#grants): `write` on the volume's catalog.

See [S3 Source](../../docs/examples/source-s3.md) for setup and usage instructions.
