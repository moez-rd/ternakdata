# Development

Running Ternakdata from a clone, to change it. To only try it, see [Quickstart](./quickstart.md).
The rules for changes are in [CONTRIBUTING.md](https://github.com/moez-rd/ternakdata/blob/main/CONTRIBUTING.md).

## Set up

Needs Docker, [Bun](https://bun.sh), [uv](https://docs.astral.sh/uv/) and Rust (for the orchestrator).

```sh
git clone https://github.com/moez-rd/ternakdata.git
cd ternakdata
bun install
sh scripts/setup-env.sh          # Windows: powershell -File scripts/setup-env.ps1
docker compose up -d --build     # the stack, built from this clone
```

`bun run build`, then `bun run up`, does the same and puts the commit in the images'
[version](./configuration.md#ternakdata-version).

## A service on the host

Stop its container, then run it from its folder. Both read the root `.env` and build the
addresses of the other services from it ([Configuration](./configuration.md)), so no other
env file is needed.

| Service | Stop | Run | Details |
|---|---|---|---|
| Control plane | `docker compose stop control-plane` | `bun run control-plane:dev` | [control-plane/README.md](https://github.com/moez-rd/ternakdata/blob/main/control-plane/README.md#development) |
| Orchestrator | `docker compose stop orchestrator` | `bun run orchestrator:dev` | [orchestrator/README.md](https://github.com/moez-rd/ternakdata/blob/main/orchestrator/README.md#development) |
| Console | — | `bun run console:dev` (hot reload at `http://localhost:5173/console/`) | |
| Console components | — | `bun run console:storybook` (Storybook at `http://localhost:6006`) | [console/README.md](https://github.com/moez-rd/ternakdata/blob/main/console/README.md#storybook) |

## Checks

`bun run check` runs every lint, type check, test and build that CI runs.
`bun run scripts:test` tests the setup-env scripts with each shell installed, and, with a fake
Docker, what the installers and the restore scripts ask of it, refuse and leave behind.

## The installer

`scripts/install.sh` and `scripts/install.ps1` install from the docs site. To try a change to
them or to the compose files, install from this clone instead, into an empty folder:

```sh
TERNAKDATA_SOURCE=/path/to/clone sh /path/to/clone/scripts/install.sh
```

`TERNAKDATA_YES=1` takes every default. CI runs it this way, then again as an upgrade, with
backups off and on.

## The restore

`scripts/restore.test.sh` proves a [restore](./backup.md#restore) with this clone's images: it
installs, loads tables, breaks one, backs up, removes everything, restores, and looks at what came
back. It takes about two minutes, and CI runs it. It refuses to run where Docker holds a Ternakdata,
so give it a Docker of its own, such as a virtual machine's:

```sh
export TERNAKDATA_IMAGE_TAG=test
bun run build
sh scripts/restore.test.sh
```

`restore.ps1` has no such test: restore a backup with it by hand when you change what it asks of
Docker.
