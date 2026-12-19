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
file; there are no empty folders. An [ingestion](./ingestion.md#files-into-a-volume) can
fill a folder from a bucket on every run.

## Access

| Who | May |
|---|---|
| Project owner | Create, rename and delete volumes. Deleting a volume deletes every file in it; first change or delete the ingestions that copy into it or read it |
| Project member | List volumes and their folders, upload, download and delete files, delete folders |

Deleting a catalog deletes its volumes and their files.

## In the console

In the **Catalog** explorer a volume sits in its namespace, beside the tables. Owners create
one from the namespace's ⋯ menu (**Create volume**), and rename or delete it from the
volume's ⋯ menu.

With a volume selected:

| To | Do |
|---|---|
| Open a folder | Click it; the path above the table leads back up |
| Upload | **Upload files**, one or many, into the folder shown. Each shows its progress. A file that stops (a broken connection) has **Resume**, which sends only the parts still missing; **Cancel** drops it |
| Download | **Download** on the file |
| Look at a PNG, JPEG, WebP or PDF | **Preview** opens it in a new tab. Other types only download |
| Use a file elsewhere | **Copy path** gives its `volume://…` path |
| Delete a file or a folder | **Delete**, then confirm. A folder goes with every file in it |
| Load files into a table | **Load into table** in the ⋯ menu (owners), for the folder shown: opens **Create ingestion** with [the volume as its source](./ingestion.md#files-of-a-volume-into-tables) |

A folder shows 200 entries at a time; **Show more** reads the next ones. Leaving the page
cancels the uploads still going.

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
| `GET /{namespace}/{name}/files/content?path=raw/a.csv` | Download it ([below](#uploading-and-downloading)) |
| `POST /{namespace}/{name}/uploads` | Start an upload: `{"path": "raw/a.csv", "size": 52428800}` |
| `GET`, `DELETE /{namespace}/{name}/uploads/{id}` | An upload and the parts it has received, or abort it |
| `PUT /{namespace}/{name}/uploads/{id}/parts/{n}` | Send part `n` (from 1) as the raw body |
| `POST /{namespace}/{name}/uploads/{id}/complete` | Join the parts into the file |

Each entry of a listing has `name`, `path` (logical), `folder`, and for files `size`,
`modified_at` and `etag`. Listings are read live from storage, so files that another
tool writes show up at once.

## Uploading and downloading

Files pass through the control plane, so the object storage never has to be reachable
from outside. Neither way holds a whole file in memory or on disk.

An upload goes in parts, so a large file survives a broken connection:

1. Start it with the file's path and size. The answer gives its `id`, `part_size` and the
   number of `parts`.
2. Send each part, in any order: `part_size` bytes, the last part the rest. An empty file
   is one empty part. A part sent again replaces the first.
3. Complete it. While parts are missing, completing fails and names them; `GET` the upload
   to see which parts arrived, and send the others.

The file then replaces any file at its path. An upload belongs to whoever started it:
no one else sees it or sends its parts. One not completed within 24 hours is aborted, and
its parts are dropped. Sizes and limits are [settings](./configuration.md)
(`VOLUME_MAX_FILE_SIZE`, `VOLUME_PART_SIZE`, `VOLUME_MAX_UPLOADS`).

A download streams the file, or the one byte range in a `Range` header (`bytes=0-1023`).
PNG, JPEG, WebP and PDF files show in the browser; every other file is downloaded, never
shown, so a page or an image with a script in it cannot run as the console.

## From runs

Ingestions [copy files into volumes](./ingestion.md#files-into-a-volume) and
[load files of volumes into tables](./ingestion.md#files-of-a-volume-into-tables). Runs hold no
storage key for volumes. The control plane's **volume signer** signs each S3
request a run makes for a volume's files; the run sends it to RustFS itself, so the bytes
never pass through the control plane. It is Iceberg's S3 remote signer: signer URI
`<control plane>/volume-signer` (`POST /volume-signer/v1/aws/s3/sign`), with a run token
as bearer ([Run tokens](./jobs-and-runs.md#run-tokens)).

| A request is signed when | |
|---|---|
| Token | A run token, while its run runs and no cancel was asked for |
| Bucket | The token's catalog's |
| Keys | Under `volumes/<id>/` of a volume of that catalog, with a path the rules above accept. So are a list's `prefix`, a copy's source and every key of a DeleteObjects |
| Reader token | `GET`, `HEAD`, lists |
| Writer token | Also `PUT`, `DELETE`, copies, multipart uploads and DeleteObjects |

Always refused: other bucket-level operations, object settings (ACLs, tags, retention, legal
hold, restore, select) and the headers `x-amz-acl`, `x-amz-grant-*` and
`x-amz-object-lock-*`. A DeleteObjects sends its body, and that body's SHA-256 in
`x-amz-content-sha256`, so RustFS refuses any other body. Errors take Iceberg's shape,
`{"error": {"message", "type", "code"}}`.
