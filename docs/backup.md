# Backup

A **backup** is an encrypted copy of the whole platform at one moment. It goes to the **backup
destination**, S3 storage or a folder of your choice, every day, while runs and queries go on.
One **recovery password** opens every backup.

## Set up

1. Set one destination in `.env`, [S3 storage](#s3-storage) or [a folder](#a-folder).
2. Save the value of `BACKUP_RECOVERY_PASSWORD` in `.env` [outside the server](#what-to-keep-outside-the-server),
   if you have not yet. setup-env made it, a random one. The [installer](./quickstart.md#1-install)
   shows it when it makes it.
3. From the folder with `compose.yaml`, let the service read `.env` again, and make the first
   backup:

   ```sh
   docker compose up -d
   docker compose run --rm backup now
   ```

From now on one is made [every day](#every-day), [checked](#checks), and old ones are removed.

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

Old versions cost storage, those of [removed backups](#which-are-kept) too. A lifecycle rule may
remove them after some weeks, but never let one remove or archive current files by age: new
backups use old files.
:::

- A provider without such policies: take a key that reads and writes in this bucket only. If it
  can remove old versions too, use object lock.
- Without `s3:DeleteObject`, backups are made, but old ones are never removed, as the log says
  after each. They also leave a few small lock files each. The key can still overwrite, so this
  does not replace versioning.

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
| `docker compose run --rm backup now` | Makes a backup, shows how it goes, checks and removes old ones |
| `docker compose run --rm backup check` | [Checks](#checks) the backups at once. With `--read-all`, reads all their data |
| `docker compose run --rm backup list` | Lists the backups, the newest first: the moment their data is from, their [Ternakdata version](./configuration.md#ternakdata-version), the installation that made them, and how much a restore would bring back |
| `docker compose logs backup` | Shows when the next one is made, and how the last ones went |

## In the console

[Platform admins](./rest-api.md#who-may-call-what) see how backups go on the page **Backups**, with
each error, without a way into the server. **Back up now** and **Check backups** do what the
[commands](#commands) `now` and `check` do.

A warning shows there, on Projects and on each project's overview. The sidebar and the account
button have a mark meanwhile.

| Warning | Until |
|---|---|
| The last backup failed, or backups are late | One succeeds |
| Backups cannot be made: a setting is wrong | It is right |
| The backup service is not running | It runs |
| A check found damage | A check of all data [finds none](#damage) |
| Backups are off | A destination is set, or you dismiss it, in this browser. It is back when backups were on in between |

## In the API

The same for programs, also for platform admins only:

| Request | Does |
|---|---|
| `GET /api/v1/backups` | Shows the state, the destination, the schedule, and the latest 100 backups and checks: the **backup history** |
| `POST /api/v1/backups` | Asks for a backup, as `now` makes it |
| `POST /api/v1/backups/checks` | Asks for a [check](#checks): with `{"reads": "all"}`, of all data |

The service takes a request within seconds. It is refused (`409`) while a backup or a check waits
or runs, and while the service is not running, backups are off or a setting is wrong.

| State | Means |
|---|---|
| `off` | No destination is set |
| `waiting` | For the first backup of this installation, also after a [restore](#restore) |
| `fine` | The last backup succeeded |
| `running` | A backup or a check runs. `problem` says what was wrong before |
| `failed` | The last backup failed, or a setting is wrong. `reason` says why |
| `late` | None succeeded for twice the time between two of the schedule |
| `not_running` | The backup service was not seen for 30 seconds |

- While a backup or a check runs, `step` says what it does, such as "Copying the files again
  (2 of 3)".
- Backups and checks of the schedule and of the [commands](#commands) are in the history too.
  Tries of the schedule that fail one after another are one item.
- When the service starts, it brings the history in line with the destination. Of a backup that it
  finds only there, the cause is not known.
- Nothing in the API deletes a backup, or changes the destination, the schedule or how many are
  kept: who takes over an admin's account cannot do so either. AI agents have no tool for backups.
- No key or password of the backups is in the API: the control plane does not get them.
- Backups need neither the control plane nor the history: without them they go on.

## Every day

A backup is made at 02:00 UTC. To change that, set these in `.env`, then run
`docker compose up -d`:

```sh
BACKUP_SCHEDULE="30 1 * * *"
BACKUP_TIMEZONE=Asia/Jakarta
```

The schedule is written [as a job's](./jobs-and-runs.md#schedule-triggers). A wrong one is named in
the log, and by `now`, and no backup is made until it is right.

| When | Then |
|---|---|
| The server was off at the time | The backup is made a minute after the next start: one, however many were missed |
| It fails | The log says why. It is tried again every hour, and a minute after a restart of the service, until one succeeds. Old backups stay meanwhile |
| One made by hand is running | That one counts, if it succeeds |
| A [check](#checks) is running | The backup is made after it |

### Which are kept

After each backup that succeeded and was [checked](#checks), old ones are removed, with the data
that no other needs. Kept are the newest backup of each of:

| The last | Change it with |
|---|---|
| 7 days that have one | `BACKUP_KEEP_DAILY` |
| 4 weeks that have one, from Monday to Sunday, this week too | `BACKUP_KEEP_WEEKLY` |

- One made by hand counts as that day's: a second one on a day replaces the first.
- Days and weeks are those of `BACKUP_TIMEZONE`.
- **What you delete stays in the backups made before**, until they are removed: about four weeks
  later.
- An installation removes only its own backups. After a restore, those of the old server stay
  until you delete them: later, start again in another empty folder, and delete the old one once
  you no longer need it.
- When they cannot be removed, the new backup counts all the same. The next one tries it again.

## Checks

A check finds damage at the destination before a restore does.

| When | What is checked |
|---|---|
| After each backup | The structure: every file that a backup needs is there, in its size. A file whose content changed passes |
| After each backup of the schedule | Also a part of the data is read again: a seventh, the next one each time. With a daily backup, everything within a week |
| `docker compose run --rm backup check` | The structure, at once |
| `… backup check --read-all` | The structure and all the data |

To read less or more often, set this in `.env`, then run `docker compose up -d`:

```sh
BACKUP_CHECK_PARTS=14   # everything in 14 backups. 1: everything after each. 0: nothing
```

:::note[Reading can cost money]
Some providers charge for each download or request. With 7 parts, a month downloads all backups
about four times. `--read-all` downloads them once.
:::

### Damage

A check that finds damage says what, in the log, and `check` and `now` fail. It changes nothing:
every backup stays, the new one too.

From then on, **no old backup is removed**, and each backup of the schedule logs the damage again,
until `check --read-all` finds none. That needs one of these:

- Put the file back, from a copy or from an [older version](#s3-storage) of the bucket.
- Start again: in `.env`, set the destination to another, empty folder, run
  `docker compose up -d`, and make a backup with `now`. Keep the old folder until the new one has
  what you need: older backups in it may still [restore](#restore).

New backups in a damaged destination use the files that are there, so they may be damaged too.

## Before an upgrade

Run again to upgrade, the [installer](./quickstart.md#1-install) first makes a backup, with the
version that is installed:

| Backups | The installer |
|---|---|
| On: `.env` names a destination | Makes a backup. When `backup now` fails, on [damage](#damage) too, it stops and changes no file |
| Off, or the installed version is from before backups | Warns, and upgrades without one |

It also stops when the installed version's backup image is gone from the server. To upgrade
without a backup, remove the destination from `.env`, and set it again afterwards.

### After a failed upgrade

The installer says when the backup it made was taken. When the new version did not start, go back
like this:

1. Keep `.env` of the install folder: it has the recovery password and where the backups are. Save
   the password outside the server, if you have not yet.
2. Do not run the installer or `backup now` again before the restore: another backup of the same
   day [takes this one's place](#which-are-kept).
3. From the install folder, remove the platform and its data, which the backup holds:

   ```sh
   docker compose down -v --remove-orphans
   ```

4. [Restore](#restore) that backup on this server, into a new folder.

The restore brings back the old version, and stays on it. To try the upgrade again, once its cause
is gone: remove `TERNAKDATA_IMAGE_TAG` from `.env`, and run the installer on the new folder.

When the upgrade stopped before anything new was started, such as at a download, the data is as it
was: fix the cause and run the installer again.

## Restore

A **restore** builds the whole platform again from one backup, on a server with Docker and without
Ternakdata. The backup comes from S3 storage or a folder.

1. **Turn the old server off** if it still runs: `docker compose stop` in its install folder. Else
   both run the same jobs.
2. Have the recovery password at hand, and where the backups are: the settings of the
   [S3 storage](#s3-storage), or the backup folder, or a copy of it, on the new server.
3. Run this on the new server, and answer its questions. Passwords and keys do not show as you
   type them.

   Linux and macOS:

   ```sh
   curl -fsSL https://moez-rd.github.io/ternakdata/restore.sh | sh
   ```

   Windows PowerShell:

   ```powershell
   irm https://moez-rd.github.io/ternakdata/restore.ps1 | iex
   ```

   It shows the backups and takes the newest unless you choose another. Then it puts everything
   back and starts it, but for the orchestrator: no job runs yet, also after a restart of the
   server.
4. Look at the platform at the address that it prints. **Access that was taken away since the
   backup is back**: take it away again, from people, members, groups and service accounts.
   The restore ends with [what is broken](#broken-tables), if anything is.
5. When people reach the new server at another address, change `ALLOWED_HOSTS` in `.env`, and the
   redirect URI at your [IdP](./authentication.md). The IdP itself must keep its address
   (`OIDC_ISSUER`; with the example Keycloak, `KEYCLOAK_PORT`): it is part of who a person is.
6. Start the orchestrator, from the install folder:

   ```sh
   docker compose up -d
   ```

| What | After the restore |
|---|---|
| Data, settings, saved secrets and logs | As in the backup. Later changes are gone |
| Runs that waited or ran | Cancelled, without a retry. A backup or check that was asked for and waited is not made either |
| Schedules | Go on with their next time. What they missed is not made up for |
| People and AI agents | Must log in again. Agents ask for permission again |
| Service account tokens (`tdk_…`) | Keep working, those revoked since the backup too. Or answer that all are to be revoked, such as when the old server may be in other hands |
| Ternakdata version | The backup's, as `TERNAKDATA_IMAGE_TAG` in `.env`. To go on to newer ones, set it to `latest` and run `docker compose pull && docker compose up -d` |
| New backups | Are made every day, in the folder or S3 storage that you restored from, with the same recovery password. `list` shows them as another installation's. [The old ones stay](#which-are-kept) |
| [What a backup does not hold](#what-is-in-a-backup) | Not back. Environments are built again when a run needs them |

It checks first, and changes nothing when the install folder is not empty, Docker holds volumes or
containers of Ternakdata (other than [environments](./architecture.md#environments)), the
processor is of another kind (Intel and AMD, or ARM), the password is wrong, the disk is too small,
a port is taken and you choose no other, or an image is missing. One that fails later, or that you
stop, removes what it put back. After a power failure, run it again: it says what to remove.

To run it without a terminal, or on other ports, give the answers beforehand. For S3 storage, set
the `BACKUP_S3_` settings under their names in `.env`, instead of `BACKUP_FOLDER`. The top of
[`restore.sh`](https://github.com/moez-rd/ternakdata/blob/main/scripts/restore.sh) and
[`restore.ps1`](https://github.com/moez-rd/ternakdata/blob/main/scripts/restore.ps1) lists them all:

```sh
export BACKUP_FOLDER=/mnt/disk/ternakdata-backups BACKUP_RECOVERY_PASSWORD=...
curl -fsSL https://moez-rd.github.io/ternakdata/restore.sh | TERNAKDATA_YES=1 CONTROL_PLANE_PORT=8001 sh
```

```powershell
$env:BACKUP_FOLDER = 'D:/ternakdata-backups'; $env:BACKUP_RECOVERY_PASSWORD = '...'
$env:TERNAKDATA_YES = '1'; $env:CONTROL_PLANE_PORT = '8001'
irm https://moez-rd.github.io/ternakdata/restore.ps1 | iex
```

### Broken tables

A restore looks for every file that a table or view needs now, without reading its rows, and lists
every volume. It names what is broken with its project and catalog, and the file that is missing.
A table breaks when a file of it is made and deleted while
[the backup copies](#how-a-backup-is-made). To make it whole again, start the orchestrator, then:

| Broken | Do |
|---|---|
| A table that an ingestion loads | Run a [full refresh](./ingestion.md#running-an-ingestion) of this table. Another run may succeed and leave it broken |
| A table that a transformation builds | Run the transformation, with [full refresh](./transformations.md#run-parameters) if the model is incremental |
| A table that a job's Python file writes | Run the job, if it replaces the table. Otherwise drop the table first |
| A table whose `….metadata.json` is missing | Nothing, or any of the above. It can still be read, and the next change of it writes a new one |
| A view | Make it again, as with a table |
| A volume or a catalog | See `docker compose logs lakekeeper rustfs` for why it did not answer, then check again. If its storage is gone, load it again into a new catalog |

- When a run fails on a missing file, drop the table from a [Python file](./scripts.md):
  `spark.sql("DROP TABLE lab.shop_raw.orders")`. Wait a minute, until
  [its files are gone](./scripts.md#dropping-a-table), and run the full refresh again.
- Files missing from a volume are not named: nothing but the files says which it had.
- What nothing can load again may be whole in another backup. Restore that one on another server to
  look.

To check again, at any time, from the install folder:

```sh
docker compose exec control-plane python -m control_plane.restore_check
```

### Images built locally

A backup of a `local-<commit>` version needs images of that commit, which no registry has. The
restore looks for them on the new server, and otherwise says how to build them. Of a `local` version
the commit is not known: build with `bun run build`, so that your backups know it.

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

- Keep the password where you keep other passwords, such as a password manager, not on the server.
- Keep the two apart: who has both can read everything, saved secrets too.
- **Reinstalling** with the installer removes `.env`, and makes another password. Backups made
  before stay in their destination, and open only with the old one. To go on using that
  destination, set the old password in the new `.env`, or start in another, empty folder.

## How a backup is made

1. The files are copied. The first time this may take hours; later only what is new is sent.
2. They are copied again, then PostgreSQL, then the files once more, at once after each other.
3. PostgreSQL's copy is checked and stored, then `.env`, the compose files and the manifest. Only
   now does the backup count.
4. The backups are [checked](#checks), [old ones](#which-are-kept) are removed, and after a backup
   of the schedule, a part is read again.

How long it takes depends on the number of files more than on their size. Measured on a computer
with 16 processor cores, with the S3 storage on the same one, while runs wrote:

| Files | Size | Step 1, little new | Step 2 | A restore |
|---|---|---|---|---|
| 12,000 | 40 MB | - | 7 s | 2 min |
| 48,000 | 200 MB | 7 s | 16 s | 2 min |
| 70,000 | 820 MB | 16 s | 27 to 37 s | 2 to 2½ min |

A [table can break](#broken-tables) only in step 2. In this test none did, in seven backups. Over
the internet, add the time to send what is new, and for a restore, to download everything.

- One that stops halfway is not listed. The next one uses what it stored, but for the last ten
  minutes at most, and removes the rest.
- One backup or check runs at a time. `now` and `check` say so when another runs.
- Installations can share a destination. While one removes old backups or checks, another waits
  for it, up to an hour, and removes nothing while the other stores. One that was killed counts as
  running for half an hour.
- One that loses its connection to the destination waits a few minutes for it, then fails.
- PostgreSQL's copy needs its size in free space on Docker's disk until it is stored.
- A table whose files are both made and deleted during step 2 can be broken in that backup. A
  restore [names it](#broken-tables).
- Files deleted while a backup is made can be back after a restore.

The service `backup` does this with [restic](https://restic.net) and PostgreSQL's own tools. It
may read everything, so it publishes no port, and runs cannot reach it. It and the control plane
meet only in two tables of PostgreSQL, with the history and the service's state. Its role `backup`
reaches no other table.
