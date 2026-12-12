# Orchestrator

Runs the runs of Ternakdata. The control plane queues a run (Run now, in the console or
with MCP); the orchestrator claims it, starts its runner (one of [`runners/`](../runners))
with the run's spec, and records how it went on the run. It also queues the runs that
jobs ask for: on their schedules, after other runs, and to retry failed ones. It is
headless: jobs, runs, their history and their logs are the control plane's, in its
database, and the console shows them.

```sh
docker compose up -d             # starts it with the rest of compose.yaml
docker compose up -d --build     # rebuilds after changing orchestrator/ or runners/
```

The image ([`Dockerfile`](Dockerfile)) bundles the compiled orchestrator, both runners in
their own Python virtual environments, and `git`. It reaches PostgreSQL inside compose and
the control plane at `CONTROL_PLANE_URL` (`http://control-plane:8000` by default).

## How a run goes

1. The control plane adds a run, `queued`, and notifies the `runs_queued` channel. So
   does the orchestrator, for the runs of jobs.
2. The orchestrator claims the oldest queued run whose target (an ingestion or a
   transformation) has no run going, and that may start now (a retry waits its delay):
   it becomes `running`, held by this orchestrator with a lease of 60 seconds. Besides
   the notification, it looks every 5 seconds.
3. It asks the control plane for the run's spec (`POST /internal/v1/runs/{id}/spec`,
   signed in with `INTERNAL_TOKEN`). The spec holds the secrets the runner needs, and
   its run tokens for the catalog server; the orchestrator passes it on and never logs it. When the target cannot run as it is now,
   a password that cannot be decrypted say, the run fails with the reason.
4. It starts the runner for the spec, writes the spec to its stdin and reads the result
   from the last line of its stdout: `{"status", "error", "result"}`. It records the
   status and error, and keeps `result` as given, without looking into it. What the runner writes to stderr goes to the run's
   log (`run_logs`), a second at most behind, up to 5 MB per run.
5. Every 20 seconds it renews the lease, and checks whether someone asked to cancel.
6. It records the outcome: `succeeded`, `failed` (with why), or `cancelled`, and in the
   same transaction queues the runs that follow from it (see Jobs).

Up to `MAX_CONCURRENT_RUNS` runs at once, one at a time per target. One more run per
target may wait: a run asked for while one waits is that one.

## Jobs

A job, defined in the control plane, runs a target with set parameters when its
triggers say, and tries a failed run again as many times as its `retries` allow.

- **Schedule**: a cron pattern in a time zone. Every 5 seconds the orchestrator works out
  when new or changed schedules fire (`next_run_at`), and queues a run for each one
  whose time has come, then moves it on to its next time. A time missed by more than 5
  minutes, because no orchestrator was running, is skipped. Several orchestrators can
  run at once: each due schedule is locked by the one that fires it.
- **After**: when a run of a target succeeds (Run now, or a job's), every enabled job
  with an after trigger on that target gets a run, `cause` `after`.
- **Retry**: when a job's run fails (not cancelled), and the job is enabled and has
  retries left, a new run of the same parameters is queued, `attempt` one higher, to
  start `retry_delay_seconds` later. A run lost with its orchestrator is retried too.

A run the jobs ask for while its target already has one waiting is not added: the
waiting one does.

## Stopping a run

- **Cancel**, in the console or the API: a queued run is cancelled at once by the
  control plane. For a running one, the control plane notifies `runs_cancel`; the
  orchestrator stops the runner and every process it started, and the run ends
  `cancelled`.
- **Timeout**: a run that takes longer than `RUN_TIMEOUT_SECONDS` is stopped and fails.
- **The orchestrator stops** (Ctrl+C, or SIGTERM): it stops its runs, which fail as
  interrupted, and exits.
- **The orchestrator dies**: its runs' leases run out. Any orchestrator fails them as
  lost within 30 seconds after that.

Stopping a runner on Windows ends its process tree with `taskkill /T /F`; elsewhere the
runner leads a process group, which gets SIGTERM, then SIGKILL after 10 seconds.

## Is one running?

While it runs, an orchestrator keeps a row in the `orchestrators` table: it adds itself
when it starts, says it is still there every 10 seconds (`seen_at`), and removes itself
when it stops. The control plane takes one not seen for 30 seconds as gone, and lists
those running at `GET /api/v1/orchestrators`; with none, the console warns that queued
runs only wait. Rows not seen for a day are removed when an orchestrator starts.

## Configuration

In compose, configuration comes from the root `.env` (see [`.env.example`](../.env.example)):
`CONTROL_PLANE_DB_PASSWORD`, `INTERNAL_TOKEN`, `CONTROL_PLANE_URL`, `MAX_CONCURRENT_RUNS`,
`RUN_TIMEOUT_SECONDS` and `ORCHESTRATOR_LOG`. `RUNNERS` (default: the two runners of this
repository) maps runner names to commands: `name=command` entries separated by `;`.

On the host (`cargo run`) it reads the nearest `.env`, the root one, without putting it
into the environment the runners inherit. When `DATABASE_URL` is unset it is built from
`CONTROL_PLANE_DB_PASSWORD` and `POSTGRES_PORT` with host `127.0.0.1`, and
`CONTROL_PLANE_URL` defaults to `http://127.0.0.1:${CONTROL_PLANE_PORT}`.

## Development

To work on the orchestrator directly on the host (needs Rust, [`uv`](https://docs.astral.sh/uv/)
and `git`):

```sh
docker compose stop orchestrator
bun run orchestrator:dev     # cargo run, in this folder
bun run orchestrator:test    # cargo test: needs bun, which the process tests run
bun run orchestrator:check   # cargo fmt --check and clippy
```

Note that a control plane on the host points run specs at compose service names
(`LAKEKEEPER_URL_INTERNAL`, `S3_ENDPOINT_INTERNAL`, `SPARK_CONNECT_URL_INTERNAL`); point
them at `127.0.0.1` in the root `.env` while running runners on the host. `ISSUER_URL` must stay the one
Lakekeeper trusts: runners on the host renew their run tokens there only if its host
resolves on the host too (for example `127.0.0.1 control-plane` in the hosts file).
