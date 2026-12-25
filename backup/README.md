# Backup

The service that copies the whole platform, encrypted, to S3 storage or a folder, and the program
that puts it back. What a backup holds, and how to make and restore one, is in
[Backup](../docs/backup.md).

A small Python program (`src/backup/`) around [restic](https://restic.net), which encrypts and
stores, and PostgreSQL 17's `pg_basebackup` and `pg_verifybackup`. It runs only in its image
([`Dockerfile`](Dockerfile)), as the services `backup` and `restore` of the root
[`compose.yaml`](../compose.yaml).

| Command | Does |
|---|---|
| `serve` | What the service runs: stays up, makes a backup at each time of the schedule, as `now` does |
| `now` | Makes a backup, checks the destination, then removes old ones |
| `check [--read-all]` | Checks the destination, and with `--read-all`, reads all data |
| `list` | Lists the complete ones |
| `restore …` | The steps of a restore, for [`scripts/restore.sh`](../scripts/restore.sh) and [`restore.ps1`](../scripts/restore.ps1), which start them and do all that needs Docker. What they must know, the steps tell them |

## In the repository

The backup destination is one restic repository. A backup is five snapshots in it, told apart by
their tags. `src/backup/backups.py` says what each holds, and in what order they are made and why.

Another tag is the installation's id: only backups with its own are removed. It is a file in the
service's own volume, which no backup holds, so a restored installation makes a new one.

| Module | What |
|---|---|
| `service.py` | What the service does: when the next backup is due, what happens after one that fails, and what is asked for in the control plane |
| `history.py` | The backup history and the service's state: two tables of the control plane, which no backup depends on |
| `schedule.py`, `clock.py` | When the schedule comes, and what time it is |
| `backups.py` | The steps of a backup, and which backups are complete |
| `retention.py` | Which backups are old, and their removal |
| `checks.py` | Checks, the part that is read next, and the damage that was found |
| `destination.py`, `s3.py` | The folder or the S3 storage: whether it may be used, and what is wrong when not |
| `restic.py`, `postgres.py` | Run restic and PostgreSQL's tools |
| `install.py`, `env_file.py` | Which files of the install folder are kept, and how `.env` is read and changed |
| `restore.py` | The steps of a restore |

## Develop

```sh
bun run backup:test                      # all tests
bun run backup:test tests/test_now.py    # one file
bun run backup:check                     # ruff and ty
bun run backup:tables                    # tests/tables.sql again, after a change of the migration
```

The tests run in the image, with a PostgreSQL made as the stack's is and an S3 storage, apart from
a running stack ([`tests/compose.yaml`](tests/compose.yaml)). They make backups, restore them and
look at what came back. For the schedule they set the service's clock. The control plane is not
there, only its two tables. Both servers stay up for the next run. After a change of the init
script in `compose.yaml`, remove them first, with
`docker compose -p ternakdata-backup-tests down`.

To move to another version of restic, change it and the checksums in the `Dockerfile` (from the
release's `SHA256SUMS`), then check that its exit codes, JSON messages, the last message of a check
that found damage and the messages of requests sent again are still those that `restic.py` reads,
that it locks the repository as said there, and the licenses below (`go version -m restic` lists the
modules).

## Licenses

restic is BSD-2-Clause; its license is in the image, in `/usr/share/doc/restic/`. The 87 Go modules
built into 0.20.0 are MIT, BSD or Apache-2.0, but for one, unchanged:
[golang-lru](https://github.com/hashicorp/golang-lru/tree/v2.0.7), MPL-2.0.
