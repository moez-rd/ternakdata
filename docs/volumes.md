# Volumes

A **volume** is a folder of files in a namespace, beside its tables: a place for data
that is not rows, such as CSV exports, PDFs or images. [Grants](#access) say who reaches
it, and the files never leave the platform's storage.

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
file, or an empty folder marker (`<folder>/`) that [Spark](#from-spark) or another tool
left. An [ingestion](./ingestion.md#files-into-a-volume) can fill a folder from a bucket on
every run.

## Access

[Grants](./projects-and-catalogs.md#grants) decide, on the volume, its namespace or its catalog.
Owners need none.

| Grant | May |
|---|---|
| `read` | See the volume, list its folders, download files |
| `write` | Also upload files, and delete files and folders |
| `write` on the namespace or catalog | Also create, rename and delete volumes. In a namespace that does not exist yet, on the catalog |

To anyone else the volume does not exist (`404`). An upload in progress stops when its owner loses
`write`: its next part is refused, and so is completing it.

Deleting a volume deletes every file in it, and the grants on it; first change or delete the
ingestions that copy into it or read it. Deleting a catalog deletes its volumes and their files.

## In the console

In the **Catalog** explorer a volume sits in its namespace, beside the tables. Create
one from the namespace's ⋯ menu (**Create volume**), and rename or delete it from the
volume's ⋯ menu. What you [may not do](#access) does not show.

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
request a run, or [Spark](#from-spark), makes for a volume's files; the run sends it to
RustFS itself, so the bytes never pass through the control plane. It is Iceberg's S3
remote signer: signer URI `<control plane>/volume-signer`
(`POST /volume-signer/v1/aws/s3/sign`), with a run token or a query token as bearer
([Machine identities](./authentication.md#machine-identities)).
`GET /volume-signer/v1/volumes/{catalog}/{namespace}/{volume}` tells where a volume's files
are (`bucket`, `prefix`, `endpoint`, `region`), for a token that reaches that volume.

| A request is signed when | |
|---|---|
| Token | A run token, while its run runs and no cancel was asked for; or a query token. Neither once its service account is disabled |
| Bucket | Of an active catalog of the token's project |
| Grant | Who the token signs in as has a [grant](./projects-and-catalogs.md#grants) on the volume, its namespace or its catalog. To write, a `write` grant. Checked at every request, so taking a grant away works at once |
| Keys | Under `volumes/<id>/` of a volume of that catalog, with a path the rules above accept. So are a list's `prefix`, a copy's source and every key of a DeleteObjects |
| Query token | `GET`, `HEAD`, lists |
| Run token | Also `PUT`, `DELETE`, copies, multipart uploads and DeleteObjects |

Always refused: other bucket-level operations, object settings (ACLs, tags, retention, legal
hold, restore, select) and the headers `x-amz-acl`, `x-amz-grant-*` and
`x-amz-object-lock-*`. A DeleteObjects sends its body, and that body's SHA-256 in
`x-amz-content-sha256`, so RustFS refuses any other body. Errors take Iceberg's shape,
`{"error": {"message", "type", "code"}}`.


## From Spark

Spark reads and writes files of volumes by their logical paths, in the
[SQL editor](./sql-editor.md) (and endpoints and MCP) and in the runs of
[transformations](./transformations.md) and [scripts](./scripts.md). Its `volume://` file system
([runners/volume-fs](https://github.com/moez-rd/ternakdata/tree/main/runners/volume-fs))
asks the [volume signer](#from-runs) where a volume's files are and to sign each request,
with the session's token. Spark holds no storage key, and sees no volume id or
bucket: paths, listings, `input_file_name()` and errors are all `volume://…`.

| Where | Token | Files of volumes in active catalogs of the project |
|---|---|---|
| SQL editor, endpoints, MCP | The query token | Read, where who runs the query has a [grant](./projects-and-catalogs.md#grants) on the volume, its namespace or its catalog |
| A transformation's or a script's run | The run token | Read, where the run-as account has such a grant; write, where that is `write`. A script also from pandas or any fsspec library ([What the code gets](./scripts.md#what-the-code-gets)) |

In SQL, name the files with Spark's ``<format>.`path` ``. The format is one of `binaryFile`,
`csv`, `json`, `orc`, `parquet`, `text` and `xml`, and the catalog one of the project's;
a query reads no other path. Reading options (`header`, a schema) need the DataFrame API.
Spark reads the files of the folder named, not those of its subfolders: name them with a
glob (`orders/*/*.csv`), or set `recursiveFileLookup` in the DataFrame API.

```sql
-- The files of a folder, with their metadata: content is read only when selected.
SELECT path, length, modificationTime FROM binaryFile.`volume://lab/shop_raw/landing/2026/`;

SELECT *, input_file_name() AS file FROM csv.`volume://lab/shop_raw/landing/2026/*.csv`;
```

A dbt run writes files with SQL, for example in a model's `post_hook`:

```sql
INSERT OVERWRITE DIRECTORY 'volume://lab/shop_raw/exports/orders' USING parquet
SELECT * FROM lab.shop_mart.fct_orders
```

With the DataFrame API (PySpark):

```python
spark.read.format("binaryFile").load("volume://lab/shop_raw/landing/").drop("content")
orders.write.mode("overwrite").parquet("volume://lab/shop_raw/exports/orders")
```

Spark writes into a `_temporary` folder first and then renames, which on object storage
copies each file once. It never deletes a volume itself: write into a folder of it.
