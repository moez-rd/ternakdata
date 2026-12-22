# Volume file system

Spark's Hadoop `FileSystem` for `volume://<catalog>/<namespace>/<volume>/<path>`, the
logical paths of [volumes](../../docs/volumes.md). It is in the Spark image, so query
sessions and dbt runs both have it.

```python
spark.read.format("binaryFile").load("volume://raw/landing/uploads/").drop("content")
```

## How it works

```mermaid
sequenceDiagram
    participant FS as volume:// file system (Spark)
    participant VS as Volume signer (control plane)
    participant S3 as RustFS
    FS->>VS: GET /v1/volumes/raw/landing/uploads (the session's token)
    VS-->>FS: bucket, prefix volumes/<id>/, endpoint
    FS->>VS: POST /v1/aws/s3/sign (the S3 request)
    VS-->>FS: signed headers, or 403
    FS->>S3: the request, signed
```

- One file system is one catalog of the session. Its token is the one the session signs in
  to that catalog with (`spark.sql.catalog.<catalog>.token`): a query token signs reads
  only.
- It sends S3 requests itself, with Java's HTTP client, so that each is signed with its own
  session's token. Hadoop's S3A could not: its signer is made with no session at hand.
- Paths, listings and errors show logical paths. Keys, volume ids and buckets stay inside.
- Folders are prefixes, kept by an empty `<folder>/` marker when empty, as in the console.
  A volume itself is always there, and is never deleted or renamed here.
- A file is written to a local file first and uploaded when closed; past
  `fs.volume.multipart.size` (64 MiB), in parts.
- A run token near its end is renewed at `spark.sql.catalog.<catalog>.oauth2-server-uri`;
  a query session's (`token-refresh-enabled=false`) is not.

Every session sets `fs.volume.impl.disable.cache=true`: Hadoop must not hand one
session's file system, and so its token, to another.

## Build and test

```sh
bun run volume-fs:test        # docker build --target volume-fs: compiles and tests
mvn -B -f runners/volume-fs verify   # with Java 17+ and Maven
```

The tests run the file system against `FakeServer`: the volume signer, the token exchange
and S3 in one process.
