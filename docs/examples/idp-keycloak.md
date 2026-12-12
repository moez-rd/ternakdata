# Keycloak IdP

Runs [Keycloak](https://www.keycloak.org) alongside Ternakdata to demonstrate OpenID Connect login, user admission, and AI agents signing in to the MCP server. Source files live in [`examples/idp-keycloak`](https://github.com/moez-rd/ternakdata/tree/main/examples/idp-keycloak).

For how authentication, roles and other IdPs work in general, see [Authentication & Users](/authentication) and [AI Agents & MCP](/agents-and-mcp).

## What it sets up

| Piece | Role |
|---|---|
| Keycloak, realm `ternakdata` | IdP with pre-imported users, groups and its one client ([`compose.yaml`](https://github.com/moez-rd/ternakdata/blob/main/examples/idp-keycloak/compose.yaml)) |
| Client `ternakdata` | The control plane (`ternakdata-example-secret`): console login (PKCE) |
| Users `alice` (`analysts`) and `bob` (`data-engineers`) | Password equals username (`alice@example.com`, `bob@example.com`) |

Keycloak only proves who people are. AI agents sign in through the control plane, and Lakekeeper, Spark and the runners trust its own [issuer](/authentication#machine-identities), so Keycloak needs no client for any of them.

Everything here uses public credentials and development mode (HTTP, in-memory database). Do not use it outside your local machine.

## Run it

The [installer](/quickstart) offers it (**example Keycloak**). In a clone of the repository
(see [Development](/development)):

```sh
docker compose -f compose.yaml -f examples/idp-keycloak/compose.yaml up -d
```

The overlay runs Keycloak and configures the control plane (`OIDC_*` and `PLATFORM_ADMINS=alice@example.com`). To include the overlay in plain `docker compose` commands, add to the root `.env`:

```sh
COMPOSE_FILE=compose.yaml,examples/idp-keycloak/compose.yaml
```

The realm is inline in the overlay and its login redirects follow `CONTROL_PLANE_PORT`.

Open `http://localhost:8000/console/` and log in as `alice`. Invite `bob@example.com` on a project's **Members** page so `bob` can log in too.

**Keycloak admin console**: `http://127.0.0.1:8180` (`admin` / `admin`).

To return to running without login, remove `COMPOSE_FILE` (if set) and wipe volumes (`docker compose down -v`).

## Connect an AI agent

1. Point an MCP client at `http://127.0.0.1:8000/mcp`, with no token. A client that supports
   Client ID Metadata Documents signs in by itself. For one that does not, register it
   under **MCP clients** and configure it with the client ID.
2. The browser opens Keycloak's login (as `alice`), then the consent page: **Connect**. The
   agent now acts as `alice`, and is listed under **Connected apps**.

See [AI Agents & MCP](/agents-and-mcp) for the flow, and for `tdk_…` tokens for apps and jobs.
