# S3 Source

A stand-in for a user's own object storage: bucket `shop-files` on its own RustFS, holding a
small shop's files. Source files live in [`examples/source-s3`](https://github.com/moez-rd/ternakdata/tree/main/examples/source-s3).
See [S3-compatible storage](/connectors/s3) for the connector.

## What it sets up

Server `source-s3`, with its S3 API at `127.0.0.1:9100` (override with `SOURCE_S3_PORT` in
`.env`). `source-s3-seed` creates the bucket and uploads the files on every start.

| Path | Files |
|---|---|
| `invoices/2025/` | `INV-0099.pdf` |
| `invoices/2026/` | `INV-0001.pdf`, `INV-0002.pdf` |
| `products/` | `catalog.pdf` |
| `products/images/` | `kopi-gayo.png`, `teh-melati.png` |

| Access key | Secret | Purpose |
|---|---|---|
| `shop-files-example` | `shop-files-secret-example` | The server's root key: for connections and administration |

## Run it

In a clone of the repository (see [Development](/development)):

```sh
docker compose -f compose.yaml -f examples/source-s3/compose.yaml up -d
```

The overlay sets `ALLOW_PRIVATE_SOURCES=true` on the control plane, so it and ingestion runs
can reach `http://source-s3:9000` on Docker's private network.

## Try it

**Connections** → new S3-compatible storage connection:

| Field | Value |
|---|---|
| `endpoint_url` | `http://source-s3:9000` |
| `bucket` | `shop-files` |
| `access_key_id` | `shop-files-example` |
| Secret access key | `shop-files-secret-example` |

Use **Check connection** and **Show tables** (its folders). In a new ingestion, **Try** a set
with prefix `invoices` and glob `**/*.pdf`: it lists the three invoices.

To copy them, first create a volume (**Catalog** → a namespace's ⋯ → **Create volume**), then
pick it as the ingestion's volume, pick the service account it
[runs as](/jobs-and-runs#run-as-account), create it,
[give](/projects-and-catalogs#grants) that account `write` on the volume's catalog and **Run**. The run copies the three invoices into
`<volume>/invoices/`; a second run finds them up to date and copies none.

## Start over

`docker compose down -v` wipes `source-s3-data` along with the rest of the stack.
