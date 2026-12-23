# Connections & Ingestions

A **connection** holds the credentials and network settings to reach an external data
source. An **ingestion** uses a connection to copy selected tables or resources into an
Iceberg namespace of a catalog, or files into a [volume](./volumes.md), powered by
[dlt](https://dlthub.com/docs). An ingestion with no connection loads
[files of a volume into tables](#files-of-a-volume-into-tables), and a
[Python ingestion](#python-ingestions) loads what its own code gives. Python code that does other
work is a job's: [Where work belongs](./overview.md#where-work-belongs).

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
| `check` | **Check connection**: connect and sign in. Every connector has it but custom |
| `list_objects` | **Show tables**: the tables it may read, with columns and primary keys; for files, the folders |
| `sample` | **Try**: the first page of a resource, or the first files of a set, before saving it |
| `incremental` | A `cursor`, to copy only what changed since the last run |
| `merge` | The `merge` mode |

`GET /api/v1/connectors` lists each kind with its capabilities and the JSON Schemas of its
settings and source; the console builds its forms from them.

Connectors: [PostgreSQL](./connectors/postgres.md), [MySQL / MariaDB](./connectors/mysql.md), [REST API](./connectors/rest_api.md), [S3-compatible storage](./connectors/s3.md) and [Custom](./connectors/custom.md), whose values and secret only a Python ingestion's code reads.
Each page lists the connector's capabilities, connection fields and ingestion fields. To add
one, see [Adding a connector](https://github.com/moez-rd/ternakdata/blob/main/CONTRIBUTING.md#adding-a-connector).

## Ingestions

An ingestion writes into one target **catalog** and **namespace**: tables, or for a
connector that reads files, a [folder of a volume](#files-into-a-volume). Its runs run as
its [run-as account](./jobs-and-runs.md#run-as-account). Table files are written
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

### Files into a volume

A connector that reads files (such as [S3](./connectors/s3.md)) copies them into a volume
of the namespace, which must exist: give `volume` and an optional `folder`. Each item (a set
of files) goes into a folder of its name below it, keeping the files' paths:

```text
volume://lab/landing/files/shop/invoices/2026/INV-0001.pdf
                     └volume└folder└set  └path below the set's prefix
```

| | |
|---|---|
| Which files | Each run copies files new or changed since their copy was written: a copy with the file's `etag`, or written after the file changed and of its size, is up to date. A changed file replaces its copy |
| Deletions | Copies of files gone from the source stay. A volume an ingestion copies into cannot be deleted |
| Access | The run holds no storage key: the [volume signer](./volumes.md#from-runs) signs each request with the [run token](./jobs-and-runs.md#run-tokens). The run-as account needs `write` on the volume |
| Result | Per set, files `copied`, `skipped` (up to date) and `failed`. If any file fails, the others are still copied, the run fails and says which file was first; the next run tries the failed ones again |

### Files of a volume into tables

An ingestion whose `source` has `"kind": "volume"` takes no `connection`. It loads CSV, JSON or
Parquet files of a volume of any catalog of the project into tables of its namespace:

```json
{
  "kind": "volume",
  "volume": "raw.landing.uploads",
  "tables": [{ "name": "orders", "path": "orders", "glob": "**/*.csv", "format": "csv", "mode": "append" }]
}
```

| Field of a table | |
|---|---|
| `path`, `glob` | The folder in the volume (empty: all of it) and which files below it: `*` within one folder, `**` across folders |
| `format` | `csv` (with a header row), `jsonl` (one object per line), `json` (an array of objects, or one object) or `parquet`. A `.gz` file is read as what it holds |
| `mode`, `primary_key` | As [write modes](#write-modes); `merge` upserts by `primary_key`, so a changed file updates its rows |

| | |
|---|---|
| Which files | `append` and `merge` read the files new or changed since the last run, by modification time. `replace` reads every file each run |
| Each row | Gets `_file_path`, the file's logical path, and `_file_modified_at` |
| Access | The run reads the volume through the [volume signer](./volumes.md#from-runs) and writes the tables with the same [run token](./jobs-and-runs.md#run-tokens). The run-as account needs `read` on the volume and `write` on the namespace |
| Errors | A file that is not its format fails the run, naming the file; nothing of that run is loaded |

`GET /api/v1/volume-source` gives its JSON Schema. In the console, **Load into table** in the
**⋯** menu of a volume, in the catalog explorer, opens **Create ingestion** for its folder.
A volume an ingestion reads cannot be deleted.

### Python ingestions

An ingestion whose `source` has `"kind": "python"` runs a [dlt source](https://dlthub.com/docs/general-usage/source)
written in Python, from a folder of a shared [workspace](./workspaces.md) of the project:

```json
{ "kind": "python", "workspace_id": "3f9a1c07be42", "folder": "ingest/shop", "main": "shop.py", "function": "source" }
```

| | |
|---|---|
| The code | `function` in `main`, a `.py` file of `folder`. It returns a `@dlt.source`, a `@dlt.resource` or a list of resources. Its resources name the tables, and their write modes, incremental cursors and schema evolution work as dlt says, as for connectors |
| What it gets | `settings` and `secret`, if the function takes them: its `connection`'s settings (a [custom](./connectors/custom.md) one's values by name) and secret. The connection may be of any kind, or none |
| Versions | It runs the version published last, as a transformation does ([Publishing workspace code](./transformations.md#publishing-workspace-code)). Only owners publish it, as its code gets the connection's secret: `POST`, `GET /versions`, `GET /versions/{number}` and `GET /changes` under `/api/v1/projects/{project}/ingestions/{ingestion}`. A `requirements.txt` in the folder gives it packages |
| Runs | Reach the internet for the whole run, as every ingestion does. stdout and stderr go to the run's log, without the secret. A run takes no `tables`: it loads every resource the code gives; a full refresh starts them all over |

In the console: **Create ingestion** → **Python code**, then the workspace and the file on its tree. **Publish** and **Versions** are on the ingestion's page. Try it with the
[Python Ingestion example](/examples/python-ingestion).

## Changing an ingestion

**Edit**, on the ingestion's page (owners), changes its name, its connection to another of the
same kind, what it copies, where, and the account it runs as. A table that changes mode keeps what it holds; the next run
writes to it in the new way. A new catalog, namespace, volume or folder starts the ingestion
over: the next run copies everything again there, and what it wrote before stays.

## Running an ingestion

When starting a manual run (**Run**, or **Run full refresh** in the **⋯** menu) or configuring a [job](./jobs-and-runs.md), two
optional parameters customize the run. A manual run that sets one needs
[use permission](./jobs-and-runs.md#use-permission):

- **Table selection** (`tables`): Run only a subset of the ingestion's tables or resources.
  When a child resource is selected, its parent resource is still read to supply path IDs.
- **Full refresh** (`full_refresh`): Empties the selected target tables, resets their
  saved cursors, and reloads all rows from scratch while preserving the tables, their
  schemas and prior Iceberg snapshot history. Use this after hard deletes in the source,
  which incremental `append` and `merge` do not propagate. For files: copies every file
  of the selected sets again, up to date or not. For files of a volume: reads every file again.
