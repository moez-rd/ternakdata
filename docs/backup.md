# Backup

A **backup** is an encrypted copy of the whole platform at one moment. It goes to the **backup
destination**, S3 storage or a folder of your choice, while runs and queries go on. One
**recovery password** opens every backup.

## Set up

1. Set one destination in `.env`, [S3 storage](#s3-storage) or [a folder](#a-folder).
2. Save the value of `BACKUP_RECOVERY_PASSWORD` in `.env` [outside the server](#what-to-keep-outside-the-server).
   setup-env made it, a random one.
3. Make the first backup, from the folder with `compose.yaml`:

   ```sh
   docker compose run --rm backup now
   ```

The recovery password belongs to the destination: with another one, the backups in it are refused,
and left as they are. To change it, start again in another empty folder.

### S3 storage

Any S3-compatible storage works. Best is one of another provider or place than the server's.

```sh
BACKUP_S3_ENDPOINT=https://s3.eu-central-1.amazonaws.com
BACKUP_S3_BUCKET=my-backups
BACKUP_S3_FOLDER=ternakdata
BACKUP_S3_ACCESS_KEY=...
BACKUP_S3_SECRET_KEY=...
```

- The address holds no bucket. Its certificate must come from a public authority. Amazon's and
  Backblaze's addresses name the region of the bucket.
- Make the bucket first: Ternakdata never makes one.
- The folder is optional, and is made by itself. Without it, the bucket must be empty.

Give the key these rights and no more. Without a folder, the second `Resource` ends in
`my-backups/*`:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:GetBucketLocation", "s3:ListBucket"],
      "Resource": "arn:aws:s3:::my-backups"
    },
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
      "Resource": "arn:aws:s3:::my-backups/ternakdata/*"
    }
  ]
}
```

:::warning[Who takes over the server has this key]
It can delete or overwrite the backups. So protect them at the provider, with an account that the
server knows nothing of:

- **Versioning** of the bucket keeps what is deleted or overwritten. The key above cannot remove
  old versions, so you can bring them back.
- **Object lock**, which needs versioning, also keeps other keys from removing them, for the time
  you set, counted from when each file was stored.

Old versions cost storage. A lifecycle rule may remove them after some weeks, but never let one
remove or archive current files by age: new backups use old files.
:::

- A provider without such policies: take a key that reads and writes in this bucket only. If it
  can remove old versions too, use object lock.
- `s3:DeleteObject` can be left out. Backups then leave a few small lock files each. The key can
  still overwrite, so this does not replace versioning.

### A folder

Make an empty one. On Windows, write it as `D:/ternakdata-backups`:

```sh
BACKUP_FOLDER=/mnt/disk/ternakdata-backups
```

:::warning[A folder on the same disk is lost with the disk]
Choose a folder on an external disk or a network share. One on the disk that holds Docker's data
does not help when that disk or the server is lost.
:::

## Commands

| Command | Does |
|---|---|
| `docker compose run --rm backup now` | Makes a backup and shows how it goes |
| `docker compose run --rm backup list` | Lists the backups, the newest first: the moment their data is from, their [Ternakdata version](./configuration.md#ternakdata-version), and how much a restore would bring back |

A backup is made only when you ask for one. There is no command to **restore** yet, to build the
platform again from a backup on an empty server.

## What is in a backup

| Part | Holds |
|---|---|
| PostgreSQL, all databases | Projects, people, grants, connections, jobs, runs, workspaces, and which files each table has |
| RustFS's data | The files of tables and volumes, and run outputs |
| `.env`, and the compose files that `COMPOSE_FILE` names | The settings and keys. Without `SECRETS_ENCRYPTION_KEY` and `LAKEKEEPER_ENCRYPTION_KEY`, the secrets saved in PostgreSQL cannot be read |
| A manifest | The moment the data is from, the kind of processor, and the versions of Ternakdata, PostgreSQL and RustFS |

Not in it:

- the identity provider, the example Keycloak too;
- the databases and other systems that connections read;
- Git repositories;
- [environments](./architecture.md#environments), which are built again from their lockfiles;
- any other file of the install folder.

## What to keep outside the server

| Keep | Because |
|---|---|
| The backup folder, or the S3 settings and a way into the storage | It holds the backups. The settings are in `.env` only |
| The recovery password | Nobody can open a backup without it. A copy is in `.env`, which is lost with the server |

Keep them apart: who has both can read everything, saved secrets too.

## How a backup is made

1. The files are copied. The first time this may take hours; later only what is new is sent.
2. They are copied again, then PostgreSQL, then the files once more, at once after each other.
3. PostgreSQL's copy is checked and stored, then `.env`, the compose files and the manifest. Only
   now does the backup count.

- One that stops halfway is not listed. The next one uses what it stored, but for the last ten
  minutes at most.
- One runs at a time.
- One that loses its connection to the destination waits a few minutes for it, then fails.
- PostgreSQL's copy needs its size in free space on Docker's disk until it is stored.
- A table whose files are both made and deleted during step 2 can be broken in that backup.
- Files deleted while a backup is made can be back after a restore.
- What you delete stays in the backups made before.

The service `backup` does this with [restic](https://restic.net) and PostgreSQL's own tools. It
may read everything, so it publishes no port, and runs cannot reach it.
