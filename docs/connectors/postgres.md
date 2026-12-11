# PostgreSQL

Copies the tables of one PostgreSQL schema. Try it with the [PostgreSQL example](/examples/source-postgres).

**Capabilities:** `check`, `list_objects`, `incremental`, `merge`.

## Connection

Use a read-only database role granted `SELECT` on the tables you want to copy.

| Field | Description |
|---|---|
| `host`, `port` | Server address (default port `5432`) |
| `database` | Database name |
| `user` | Login user |
| `secret` | The user's password |
| `sslmode` | `disable`, `allow`, `prefer` (default), `require`, `verify-ca` or `verify-full` |

Use **Show tables**, on the connection or when building an ingestion, to see the tables of a
schema with their columns and primary keys.

## Ingestion

- **Schema** (`db_schema`): Source PostgreSQL schema (default `public`).
- **Tables**: One or more tables, each with its `mode`, `primary_key` (required for
  `merge`; pre-filled from the source table), and optional `cursor` column (for example
  `updated_at` or a monotonically increasing `id`) for incremental reads.
