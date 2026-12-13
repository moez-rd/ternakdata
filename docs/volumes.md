# Volumes

A **volume** is a folder of files in a namespace, beside its tables: a place for data
that is not rows, such as CSV exports, PDFs or images. Volumes follow the catalog's
access, and the files never leave the platform's storage.

## Names and paths

A volume is named like a table, `catalog.namespace.volume`. Each file has a **logical
path**, the same wherever it is used:

```text
volume://lab/shop_raw/landing/2026/orders.csv
         └catalog └namespace └volume └path in the volume
```

| Part | Rule |
|---|---|
| Volume name | Lowercase letters, digits and `_`, starting with a letter or `_`, up to 63 characters |
| Namespace | A plain identifier, created with the volume if it does not exist |
| Path in the volume | Folders separated by `/`. No `..`, `.`, empty parts, `\`, control characters or leading `/`, also when percent-encoded; at most 900 bytes |

Renaming a volume changes its paths but moves no file. Folders exist while they hold a
file; there are no empty folders.

## Access

| Who | May |
|---|---|
| Project owner | Create, rename and delete volumes. Deleting a volume deletes every file in it |
| Project member | List volumes and their folders, see a file's details, delete files and folders |

Deleting a catalog deletes its volumes and their files.

## API

Under `/api/v1/projects/{project}/catalogs/{catalog}/volumes`. A path in a volume goes in
the `path` query parameter.

| Method and path | Does |
|---|---|
| `GET /` | List the catalog's volumes (`?namespace=` for one namespace) |
| `POST /` | Create a volume: `{"namespace": "shop_raw", "name": "landing"}` |
| `GET`, `PATCH`, `DELETE /{namespace}/{name}` | Get, rename (`{"name": …}`) or delete one (`?confirm_name=` its name) |
| `GET /{namespace}/{name}/folders?path=raw` | One level of a folder: its folders and files, in pages (`limit`, `cursor`) |
| `DELETE /{namespace}/{name}/folders?path=raw` | Delete every file under a folder |
| `GET`, `DELETE /{namespace}/{name}/files?path=raw/a.csv` | A file's details (size, time, etag), or delete it |

Each entry of a listing has `name`, `path` (logical), `folder`, and for files `size`,
`modified_at` and `etag`. Listings are read live from storage, so files that another
tool writes show up at once.

Uploading and downloading files, the console, and reading volumes from runs and Spark
come next.
