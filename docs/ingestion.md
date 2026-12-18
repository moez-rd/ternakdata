# Connections & Ingestions

A **connection** holds the credentials and network settings to reach an external data
source. An **ingestion** uses a connection to copy selected tables or resources into an
Iceberg namespace of a catalog, powered by [dlt](https://dlthub.com/docs).

Each connection has a **kind**, served by a connector, and one write-only `secret`: a
database password, an API token or a client secret, as its kind takes it. Secrets are encrypted at rest with
`SECRETS_ENCRYPTION_KEY`. Once saved, a secret can be replaced but never read back; logs and
error messages redact it automatically. It is sent only where it was given for: changing the
host, port or user of a database, or the server, token URL or way to sign in of a REST API,
needs the secret again; so does another service or access key of S3.

## Connections

What the console and the API offer for a connection depends on its connector's
**capabilities**:

| Capability | Offers |
|---|---|
| `check` | **Check connection**: connect and sign in. Every connector has it |
| `list_objects` | **Show tables**: the tables it may read, with columns and primary keys; for files, the folders |
| `sample` | **Try**: the first page of a resource, or the first files of a set, before saving it |
| `incremental` | A `cursor`, to copy only what changed since the last run |
| `merge` | The `merge` mode |

`GET /api/v1/connectors` lists each kind with its capabilities and the JSON Schemas of its
settings and source; the console builds its forms from them.

Connectors: [PostgreSQL](./connectors/postgres.md), [MySQL / MariaDB](./connectors/mysql.md), [REST API](./connectors/rest_api.md) and [S3-compatible storage](./connectors/s3.md).
Each page lists the connector's capabilities, connection fields and ingestion fields. To add
one, see [Adding a connector](https://github.com/moez-rd/ternakdata/blob/main/CONTRIBUTING.md#adding-a-connector).

## Ingestions

An ingestion writes into one target **catalog** and **namespace**. Table files are written
through Lakekeeper (remote signing) into the catalog's RustFS bucket, while dlt stores its
incremental cursor state beside the tables, under the namespace, with
[keys limited to that namespace](./jobs-and-runs.md#storage-keys). Nothing is kept on the
runner's local disk between runs.

### Write modes

| Mode | Behavior |
|---|---|
| `replace` | Replaces the target table contents with a fresh copy of the source on every run |
| `append` | Appends rows. With a cursor, copies only rows past the last run's cursor; without one, appends every row read |
| `merge` | Upserts rows by `primary_key`. Requires at least one primary key column |

## Running an ingestion

When starting a manual run (**Run**, or **Run full refresh** in the **⋯** menu) or configuring a [job](./jobs-and-runs.md), two
optional parameters customize the run:

- **Table selection** (`tables`): Run only a subset of the ingestion's tables or resources.
  When a child resource is selected, its parent resource is still read to supply path IDs.
- **Full refresh** (`full_refresh`): Empties the selected target tables, resets their
  saved cursors, and reloads all rows from scratch while preserving the tables, their
  schemas and prior Iceberg snapshot history. Use this after hard deletes in the source,
  which incremental `append` and `merge` do not propagate.
