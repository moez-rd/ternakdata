# MySQL / MariaDB

Copies the tables of one MySQL or MariaDB database. Try it with the [MySQL example](/examples/source-mysql).

**Capabilities:** `check`, `list_objects`, `incremental`, `merge`.

## Connection

Use a database user granted `SELECT` on the tables you want to copy.

| Field | Description |
|---|---|
| `host`, `port` | Server address (default port `3306`) |
| `database` | The database (schema) whose tables to copy |
| `user` | Login user |
| `secret` | The user's password |
| `tls` | `disable`, `prefer` (default), `require` (encrypts, does not check the certificate) or `verify-full` |

Use **Show tables**, on the connection or when building an ingestion, to see the tables of the
database with their columns and primary keys.

## Ingestion

**Tables**: One or more tables, each with its `mode`, `primary_key` (required for `merge`;
pre-filled from the source table), and optional `cursor` column (for example `updated_at`
or a monotonically increasing `id`) for incremental reads. Changes are found by the cursor
only: MySQL binlog replication (CDC) is not supported.
