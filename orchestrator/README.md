# Orchestrator

Runs the runs of Ternakdata. The control plane queues a run (Run now, in the console or
with MCP); the orchestrator claims it, starts its runner (one of [`runners/`](../runners))
in a container of its own with the run's spec, and records how it went on the run. It also queues the runs that
jobs ask for: on their schedules, after other runs, and to retry failed ones, and installs
the packages of published versions (environments). It is
headless: jobs, runs, their history and their logs are the control plane's, in its
database, and the console shows them.

```sh
docker compose up -d             # starts it with the rest of compose.yaml
docker compose up -d --build     # rebuilds after changing orchestrator/ or runners/
```

The image ([`Dockerfile`](Dockerfile)) holds only the compiled orchestrator. It reaches
PostgreSQL inside compose, the control plane at `CONTROL_PLANE_URL`
(`http://control-plane:8000` by default), and the Docker Engine through its socket,
mounted from the host, to make run containers from the runner image
([`runners/Dockerfile`](../runners/Dockerfile)). The socket gives root on the host: the
orchestrator runs no user code, and run containers get no socket.

## How a run goes

1. The control plane adds a run, `queued`, and notifies the `runs_queued` channel. So
   does the orchestrator, for the runs of jobs.
2. The orchestrator claims the oldest queued run whose target (an ingestion, a
   transformation or a script) has no run going, and that may start now (a retry waits its delay):
   it becomes `running`, held by this orchestrator with a lease of 60 seconds. Besides
   the notification, it looks every 5 seconds.
3. It asks the control plane for the run's spec (`POST /internal/v1/runs/{id}/spec`,
   signed in with `INTERNAL_TOKEN`). The spec holds the secrets the runner needs, and
   its run token for the catalog server; the orchestrator passes it on and never logs it. When the target cannot run as it is now,
   a password that cannot be decrypted say, the run fails with the reason.
4. It makes the run's container ([Run containers](../docs/architecture.md#run-containers)),
   starts `<runner>-runner` in it, writes the spec to its stdin and reads the result
   from the last line of its stdout. The runner of a transformation or a script fetches its code first,
   online; when it says so on stdout (`{"event": "fetched"}`), the orchestrator takes the
   container off the internet, or stops it if it cannot. The result: `{"status", "error", "result"}`. It records the
   status and error, and keeps `result` as given, without looking into it. What the runner writes to stderr goes to the run's
   log (`run_logs`), a second at most behind, up to 5 MB per run. Then it removes the
   container.
5. Every 20 seconds it renews the lease, and checks whether someone asked to cancel.
6. It records the outcome: `succeeded`, `failed` (with why), or `cancelled`, and in the
   same transaction queues the runs that follow from it (see Jobs).

Up to `MAX_CONCURRENT_RUNS` runs at once, one at a time per target. One more run per
target may wait: a run asked for while one waits is that one.

## Environments

An environment is the packages of a published version's lockfile
([Environments](../docs/architecture.md#environments)). The control plane queues one at
publish and notifies `environments_queued`; the orchestrator claims it as it claims runs
(a lease of 60 seconds, renewed every 20, and a look every 5 seconds), up to 2 at once:

1. It removes what an earlier build of it left, makes the environment's volume, and starts
   a build container of the runner image on the builds network with the volume at
   `/environment`.
2. It writes the lockfile to the container's stdin; `uv pip sync` installs it. What uv
   writes to stderr goes to the environment's log.
3. Exit code 0: `ready`. Otherwise, or past `RUN_TIMEOUT_SECONDS`, `failed` with why, and
   the volume is removed. An orchestrator that stops queues its builds again.

A run whose spec names an environment gets its volume read-only at `/environment`; it
fails at once if the volume is gone. Every 30 seconds the orchestrator also queues again
builds whose lease ran out and ready environments without a volume, and removes the
volumes of its deployment whose environment is no more.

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
  orchestrator stops the run's container, and the run ends `cancelled`.
- **Timeout**: a run that takes longer than `RUN_TIMEOUT_SECONDS` is stopped and fails.
- **The orchestrator stops** (Ctrl+C, or SIGTERM): it stops its runs, which fail as
  interrupted, and exits.
- **Out of memory**: a run over `RUN_MEMORY` is stopped by the kernel and fails, saying so.
- **The orchestrator dies**: its runs' leases run out. Any orchestrator fails them as
  lost within 30 seconds after that.

A stopped container gets SIGTERM, then SIGKILL after 10 seconds, and is removed. Every 30
seconds, and when it starts, an orchestrator removes the run containers whose runs are
no longer running: those an orchestrator that stopped left behind.

## Is one running?

While it runs, an orchestrator keeps a row in the `orchestrators` table: it adds itself
when it starts, says it is still there every 10 seconds (`seen_at`), and removes itself
when it stops. The control plane takes one not seen for 30 seconds as gone, and lists
those running at `GET /api/v1/orchestrators`; with none, the console warns that queued
runs only wait. Rows not seen for a day are removed when an orchestrator starts.

## Configuration

In compose, configuration comes from the root `.env` (see [`.env.example`](../.env.example)):
`CONTROL_PLANE_DB_PASSWORD`, `INTERNAL_TOKEN`, `CONTROL_PLANE_URL`, `MAX_CONCURRENT_RUNS`,
`RUN_TIMEOUT_SECONDS`, `RUN_CPUS`, `RUN_MEMORY` and `ORCHESTRATOR_LOG`
([Configuration](../docs/configuration.md)). Compose also sets `RUNNER_IMAGE` from
`TERNAKDATA_IMAGE_TAG`, and `RUNS_NETWORK`, `RUNS_INTERNET_NETWORK` and `BUILDS_NETWORK`
from its project name (`ternakdata_runs`, `ternakdata_runs-internet`, `ternakdata-builds`,
the defaults outside compose). The orchestrator makes the builds network when it is not
there: compose makes no network that no service is on.
Run containers are labelled with their run (`ternakdata.run`) and their deployment
(`ternakdata.scope`, the runs network's name); build containers and environment volumes
with their environment (`ternakdata.environment`) and their deployment. An orchestrator
removes leftovers of its own deployment only, so stacks sharing a Docker Engine leave each
other's alone. `docker compose down -v` leaves environment volumes: the next orchestrator
removes those no environment row names.

On the host (`cargo run`) it reads the nearest `.env`, the root one, without putting it
into its environment. When `DATABASE_URL` is unset it is built from
`CONTROL_PLANE_DB_PASSWORD` and `POSTGRES_PORT` with host `127.0.0.1`, and
`CONTROL_PLANE_URL` defaults to `http://127.0.0.1:${CONTROL_PLANE_PORT}`.

## Development

To work on the orchestrator directly on the host (needs Rust, and the Docker Engine at
`DOCKER_HOST` or its default socket; runs still run in containers on the compose
networks):

```sh
docker compose stop orchestrator
bun run orchestrator:dev              # cargo run, in this folder
bun run orchestrator:test             # cargo test
bun run orchestrator:test:isolation   # real run containers: needs the stack and the runner image
bun run orchestrator:check            # cargo fmt --check and clippy
```

The isolation tests check what a run container can see and reach: no environment,
only the control plane, Lakekeeper and RustFS on the network, nothing of another run,
the memory limit, and that containers are removed. For builds: a build reaches the
internet and nothing of the platform, and a run imports an installed package, read-only
and offline. They need the internet.
