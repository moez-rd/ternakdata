# Jobs & Runs

A **run** is one execution of a **target**: an ingestion, a transformation or a script. A
**job** automates a target with preset run parameters, firing on cron schedules, after upstream
targets succeed, and retrying failed runs. A [script](#scripts) is a Python file or notebook of
the job's own.

![How a run goes](./images/runs.svg)

## In the console

**Monitoring › Runs** lists the project's latest 100 runs of every target, with their target,
status, start, duration and who started them; filter and sort them there. Each ingestion,
transformation and job page also has a **Runs** tab listing its latest 20 runs. For a job's
[script](#scripts) the tab shows the version or commit that each run used, and links to the
notebook it executed. Each run has its own page: its status (refreshed while it goes on), target, who started it (a
person with **Run**, a job's trigger or retry, or both for **Run** on a job), the
[service account it runs as](#run-as-account), start, duration and mode (the tables, dbt command or Python parameters it was asked for). **Cancel run** stops it while it is
queued or running. The **Log** tab follows the log while the run goes on; **Download log**
saves it. A notebook's run also has an **Output** tab: the executed notebook, once the run
has ended ([Run outputs](./transformations.md#run-outputs)).

The API names who started a run in `started_by`, unset for a job's trigger or retry.

## Run-as account

Every target names a [service account](./agents-and-mcp.md#service-accounts) of its project,
its **run-as account**. All its runs run as that account, whoever or whatever starts them.
Owners pick it in the target's form, under **Destination**, or create one there; members see
it on the target's page. A script's is picked under **Access** while its job is made, and changed
through the API ([Changing and deleting it](#changing-and-deleting-it)).

| When | What happens |
|---|---|
| A run starts | It records the target's account of that moment, and keeps it. A queued run or a retry takes the one the target has when it starts |
| The account is disabled | **Run** is refused with `409`, on the target and on its jobs. A run that a trigger or a retry starts, or that was already queued, fails with the reason. A run that is going loses its access ([Run tokens](#run-tokens)) |
| The account may not write the target's namespace or volume, or read its source volume | The run fails before its container starts, whatever started it, and names the missing [grant](./projects-and-catalogs.md#grants) |
| The account is to be deleted | Refused with `409` while targets or [query endpoints](./data-sharing.md#run-as-account) run as it, naming them |

The API takes it as `run_as_id` and shows it as `run_as`, on a run unset until it starts and
once the account is deleted. A run signs in to the catalog server as the account
([Run tokens](#run-tokens)), and reaches what the account's
[grants](./projects-and-catalogs.md#grants) give: `write` on each catalog, namespace or volume it writes
to, `read` on what it only reads. A new account has none.

Before a run starts, `write` is checked on one place: the namespace an ingestion loads into, the
volume it copies into, or a transformation's default namespace. For an ingestion that loads files
of a volume, so is `read` on that volume. A grant on what holds the place counts too. A target
saved without [warns](./projects-and-catalogs.md#missing-grants). Nothing is checked for a script.
What else the code reads or writes is known only as it runs: there the run fails, and says of a
table it does not find `not found, or the run's service account has no access`.

### Use permission

What runs as an account may reach data that a member does not, so what a member may do with
its targets depends on **use permission** on that account:

| | Any member | With use permission |
|---|---|---|
| Start a run with the default parameters | Yes | Yes |
| Start a run with others: a full refresh, some tables, a dbt selection, a Python parameter's value | `403` | Yes |
| Start a target with a [required parameter](./transformations.md#parameters) | `403` | Yes |
| **Run** a job, with the parameters its owner set; cancel a run | Yes | Yes |
| Run a job's script with other values | `403` | Yes |
| Publish a [transformation](./transformations.md#publishing-workspace-code) or a job's [script](#scripts) | `403` | Yes |
| See a run's status, times, cause, who started it, attempt, code version or commit, main file and missing grant | Yes | Yes |
| See its [details](#run-details) | Hidden | Yes |

Owners and platform admins have it on every account of the project, and an account on itself.
Owners give it to members, people and service accounts alike, under **Who may use it** on the
account's page, where every member sees who has it. It ends when an owner takes it away or
the member leaves the project. In the API: `GET`, `PUT` and `DELETE` under
`/api/v1/projects/{project}/service-accounts/{account}/users`; a target tells its caller in
`use_permission`.

Creating, changing and deleting targets, jobs, query endpoints and collections, and publishing
a [Python ingestion](./ingestion.md#python-ingestions), stay with owners.

### Run details

A run's **details** can hold data: its parameters, error, result, log and
[output](./transformations.md#notebooks). Only people with use permission on the account the run
recorded see them, whatever its target runs as now. Whoever started the run gets no exception.

| The run | Who sees its details |
|---|---|
| Has not started | People who may use its target's account |
| Has started | People who may use the account it recorded |
| Its account was deleted | Owners |

To everyone else the console says who can see them. The API sets `details_visible` to `false` and
leaves `parameters`, `error` and `result` empty, so an empty `error` does not mean that nothing
failed: `status` tells. Only an `error` that names a [missing grant](#run-as-account) is shown to
every member: it holds no data. `/logs` and `/output` answer `403` and name the account.

## Concurrency and queueing rules

- **One active run per target**: A target never runs twice at the same time, even across
  multiple orchestrator replicas.
- **At most one waiting run per target**: If a target is already `running` and one run is
  already `queued`, additional requests coalesce into that waiting run rather than piling
  up a backlog.
- **Platform concurrency**: Each orchestrator replica runs up to `MAX_CONCURRENT_RUNS`
  (default `4`) targets simultaneously.

## Run lifecycle

| Status | Meaning |
|---|---|
| `queued` | Waiting for an orchestrator slot and for its target to be free (and past `not_before` on a retry) |
| `running` | Claimed by an orchestrator with a 60-second lease, renewed every 20 seconds. Live `stderr` streams into the run log (up to 5 MB) |
| `succeeded` | Completed with exit code `0`. Records the runner's `result`: row counts per table (ingestions) or the commit of code from Git (transformations and scripts) and node results (dbt). The API leaves out fields it does not know, and shows a result of no known shape as unset |
| `failed` | Exited non-zero, could not start (for example an undecryptable secret or a [run-as account](#run-as-account) that is disabled or misses a grant), went over `RUN_MEMORY`, hit `RUN_TIMEOUT_SECONDS`, or lost its orchestrator lease |
| `cancelled` | Stopped by a user before or during execution |

However a run that started ends, [access to what it created](./projects-and-catalogs.md#grants-go-by-name)
is then put right. The project's next run waits for that, at most 30 seconds.

### Cancelling and timeouts

- **Queued runs** cancel immediately in the control plane.
- **Running runs** notify the holding orchestrator (`runs_cancel`), which stops the run's
  [container](./architecture.md#run-containers) (`SIGTERM`, then `SIGKILL` after 10
  seconds) and removes it.
- **Timeouts**: Any run exceeding `RUN_TIMEOUT_SECONDS` (default `3600`, 1 hour) is
  terminated and marked `failed`.
- **Orchestrator shutdown or crash**: A graceful stop (`SIGTERM`) interrupts active runs
  immediately; if an orchestrator crashes hard, its active runs are reaped as lost once
  their 60-second lease expires.

## Run tokens

A run signs in to the catalog server (Lakekeeper) with one **run token** from the control
plane's [issuer](./authentication.md#machine-identities), whatever its kind. The token is its
[run-as account](#run-as-account)'s, so Lakekeeper's audit log names the account, and its
[grants](./projects-and-catalogs.md#grants) decide what the run reaches. Giving or taking one
works at once, also for a running run. The spec holds no IdP secret.

- A token lasts `RUN_TOKEN_LIFETIME` (default `PT10M`, between `PT1M` and `PT1H`), so a
  leaked one is soon useless.
- While the run is `running`, the token is renewed at `POST /oauth/token` (RFC 8693 token
  exchange) before it expires: by the dlt runner, and for the others by Spark and the dbt or Python runner.
  A run may last much longer than one token.
- Once the run has ended, a cancel was asked for or its account is disabled, renewal is
  refused, and the token stops working within one lifetime. So it is while its account loses
  access that Lakekeeper [still gives](./projects-and-catalogs.md#while-lakekeeper-is-down);
  a run that would start then fails with the reason.
- The same token gets the run's S3 requests for files of volumes signed
  ([Volumes](./volumes.md#from-runs)), and keeps a notebook's
  [output](./transformations.md#run-outputs). Both are refused at once in those cases.

## Storage keys

Table files are read and written through Lakekeeper, which signs each file request for a
valid run token (remote signing). dlt also keeps its own files (its state, with the
cursors, and its load records) beside the tables, outside any table, so an ingestion run
gets **storage keys** too:

- Temporary RustFS keys (STS `AssumeRole`), made by the control plane when the run starts.
- They reach only `<catalog bucket>/<namespace>/`: the ingestion's tables and dlt's files,
  nothing else in the catalog or in other catalogs.
- They are made only once the run's account proves to have a `write` grant on the namespace or
  its catalog.
- **They cannot be taken back**: not by taking the grant away, disabling the account or
  cancelling the run. They work until they expire, after `RUN_TIMEOUT_SECONDS` (default one
  hour; at least 15 minutes and at most 12 hours, which RustFS allows). They are not renewed.
- Transformations and scripts get none: Spark reaches files through Lakekeeper only. Nor does an
  ingestion into a volume: the [volume signer](/volumes#from-runs) signs its requests.

## Jobs

**Pipelines › Jobs** lists the project's jobs: what each runs, when, and its next time. Owners make
one with **Create job**.

A job's page has the tabs **Overview**, **Runs** and, for a [script](#scripts) from a workspace,
**Versions**. Its buttons show only to those who may use them:

| Button | Who | What it does |
|---|---|---|
| **Run** | Members | Starts it as it is, also while it is disabled |
| **Run with other values** | [Use permission](#use-permission) | Starts a script with other values for its parameters, once |
| **Publish** | Use permission | Shows what changed in the script's workspace folder since the latest version, and publishes it as the next. The page also says how many files changed |
| **Edit** | Owners | Changes its triggers, its retries, its name, and what each run of an ingestion or a transformation does |
| **Disable job**, **Enable job** | Owners | Turns `enabled` off or on |
| **Delete job** | Owners | Asks to type its name. The runs of an ingestion or a transformation stay in its history, and those that wait are cancelled. For a script, see [Changing and deleting it](#changing-and-deleting-it) |

A job runs one ingestion or transformation, or a script of its own (fixed at creation), and
defines:

| Field | Description |
|---|---|
| `target` | Target to execute (`{"kind": "ingestion" \| "transformation", "id": "…"}`), or: |
| `script` | The [script](#scripts) to make and execute. Reading the job gives it as `target` too, of kind `script` |
| `parameters` | Run parameters passed to every run of this job (`tables` / `full_refresh` for ingestions; `command` / `select` / `exclude` / `full_refresh` for dbt transformations; `parameters` for Python ones; a [list](#scripts) for a script) |
| `triggers` | Up to 20 `schedule` and/or `after` triggers |
| `retries` | Number of automatic retry attempts after a `failed` run (`0`–`10`, default `0`). Cancelled runs are never retried |
| `retry_delay_seconds` | Delay before a retry run may start (`0`–`86400`, default `60`) |
| `enabled` | Turning `enabled` off pauses schedules and `after` triggers and cancels any currently waiting runs of the job |

**Run** starts the job's target as the job says. It is refused while the
[packages](./workspaces.md#packages) of the code are being installed, or when they could not be;
a run that a trigger starts then fails with that reason.

### Scripts

A **script** is a Python file or notebook for any work: maintenance, exports, checks, tables. It
belongs to one job, with the same id and name. The console calls it by what it is: a Python file or
a notebook. **Create job** asks for:

| Card | What |
|---|---|
| **What it runs** | **Python file or notebook**, and its code: a file picked in a shared workspace with the **Folder to publish**, or a repository, branch or tag, file and optional token ([Workspace or Git](#workspace-or-git)) |
| **Parameters** | Values the code reads |
| **Access** | The [run-as account](#run-as-account), with what its grants let it read and write, and an optional default catalog and namespace |

The folder to publish is filled in with the file's own folder. Pick the whole workspace when the
code imports from other folders. For workspace code the button is **Create and publish**.

Changing its code, parameters, account or default goes through the API
([Changing and deleting it](#changing-and-deleting-it)). Making a job through the API:

```json
{
  "display_name": "Daily report",
  "script": {
    "code": {"kind": "workspace", "workspace_id": "…", "folder": "reports", "main": "daily.py"},
    "run_as_id": "…",
    "catalog": "mart",
    "namespace": "sales"
  },
  "parameters": [{"name": "day", "type": "date", "value": "2026-12-31"}],
  "triggers": [{"kind": "schedule", "cron": "0 6 * * *"}]
}
```

| Field | Description |
|---|---|
| `code` | A `.py` file or notebook (`main`), and where it is ([Workspace or Git](#workspace-or-git)) |
| `code_secret` | The access token of a private Git repository. Encrypted at rest and write-only: `has_code_secret` says whether there is one |
| `run_as_id` | Its [run-as account](#run-as-account) |
| `catalog`, `namespace` | Optional, together: where a table that the code names without them is. Without them, the code writes `catalog.namespace.table` |
| `parameters` | Of the job, up to 20: each with a name, a [type](./transformations.md#parameters) and a value |

- **What the code gets**: the same as a [Python](./transformations.md#what-the-code-gets) or
  [notebook](./transformations.md#notebooks) transformation.
- **Other values for one run**: `POST …/jobs/{job}/runs` with
  `{"parameters": {"day": "2026-12-01"}}`. A retry keeps them.
- **Grants**: none is checked before a run. What the code may not read or write fails there.

#### Workspace or Git

Fixed when the job is made:

| `code.kind` | Where the file is | What a run gets |
|---|---|---|
| `workspace` | `main` in `folder` of the shared workspace `workspace_id` | The version of the folder published last, with its [packages](./workspaces.md#packages) |
| `git` | `main` in the repository `url` (`https://` or `http://`), on the branch or tag `ref` (default `main`). `username` goes with the token (default `x-access-token`) | The latest commit, which the run records in its `result`. A `requirements.txt` is not installed |

Making a job with workspace code publishes the folder as version 1. If the file is missing or the
packages cannot be resolved, no job is made and the answer says why. Later edits run once they
are published: `/versions` and `/changes` under the job work
[as for a transformation](./transformations.md#publishing-workspace-code). For code from Git they
answer `400`.

#### Changing and deleting it

Owners change it with `PATCH …/jobs/{job}`, giving only what changes, as in
`{"script": {"run_as_id": "…"}}`:

| Change | Counts from |
|---|---|
| `code` of a workspace: another file, folder or shared workspace | The next publish. Until then runs keep the published code |
| `code` from Git: another file, repository, branch or tag | The next run that starts. A new `url` removes the saved token, unless `code_secret` gives a new one |
| `code_secret` | The next run that starts. Empty removes it |
| `run_as_id`, `catalog`, `namespace` | The next run that starts. `null` for both `catalog` and `namespace` takes the default away |
| `parameters` | The next run that is queued. A waiting run and a retry keep theirs |

What it uses, and what goes with it:

| Deleting | What happens |
|---|---|
| Its job | Deletes the script, all its runs with their logs and outputs, waiting ones too, and its versions. Refused with `409` while a run is going, and while another job runs after it, naming that job |
| Its default catalog | The job stays, without a default |
| Its run-as account, or the workspace its code is in | Refused with `409`, naming the job |

### Schedule triggers

Runs the job on a 5-field cron expression evaluated in an IANA time zone:

- **Cron**: `minute hour day-of-month month day-of-week` (for example `30 2 * * MON-FRI`
  or `0 */6 * * *`), or `@hourly`, `@daily`, `@weekly`, `@monthly`, `@yearly`.
- **Time zone**: Any IANA zone name (default `UTC`, for example `Asia/Jakarta`).
- **Missed runs**: If no orchestrator was running and a scheduled time passed more than
  **5 minutes** ago, that occurrence is skipped and the schedule advances to the next
  future slot.

### `after` triggers

Chains targets into a DAG within a project:

- Watches another target in the same project: for a job's script, `{"kind": "script", "id": "…"}`
  with the job's id.
- Whenever **any** run of that upstream target finishes `succeeded` (whether started
  manually with **Run** or by another job), every enabled job with an `after` trigger
  on it queues a run (`cause = after`).
- Self-dependencies and dependency cycles across jobs are rejected when saving a job.

## Checking orchestrator health

The console displays a warning banner whenever no active orchestrator has reported a
heartbeat within the last 30 seconds (`GET /api/v1/orchestrators`). While no orchestrator
is running, queued runs wait and schedules do not fire.
