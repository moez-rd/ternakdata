# Keycloak IdP

Runs [Keycloak](https://www.keycloak.org) alongside Ternakdata to demonstrate OpenID Connect login, user admission, and an IdP service account calling the API. Source files live in [`examples/idp-keycloak`](https://github.com/moez-rd/ternakdata/tree/main/examples/idp-keycloak).

For how authentication, roles and other IdPs work in general, see [Authentication & Users](/authentication) and [AI Agents & MCP](/agents-and-mcp).

## What it sets up

| Piece | Role |
|---|---|
| Keycloak, realm `ternakdata` | IdP with pre-imported users, groups and clients ([`realm.json`](https://github.com/moez-rd/ternakdata/blob/main/examples/idp-keycloak/realm.json)) |
| Client `ternakdata` | The control plane (`ternakdata-example-secret`): console login (PKCE). The only login client |
| Client `ternakdata-agent` | Example service account (`ternakdata-agent-example-secret`), fixed subject `a9e47000-0000-4000-8000-000000000001` |
| Users `alice` (`analysts`) and `bob` (`data-engineers`) | Password equals username (`alice@example.com`, `bob@example.com`) |

Keycloak only proves who people are. Lakekeeper, Spark and the runners trust the control plane's own [issuer](/authentication#machine-identities), not Keycloak, so the overlay leaves them alone.

Everything here uses public credentials and development mode (HTTP, in-memory database). Do not use it outside your local machine.

## Run it

From the repo root:

```sh
docker compose -f compose.yaml -f examples/idp-keycloak/compose.yaml up -d
```

The overlay runs Keycloak and configures the control plane (`OIDC_*` and `PLATFORM_ADMINS=alice@example.com`). To include the overlay in plain `docker compose` commands (and `bun run up`/`down`), add to the root `.env`:

```sh
COMPOSE_FILE=compose.yaml:examples/idp-keycloak/compose.yaml
```

Open `http://localhost:8000/console/` and log in as `alice`. Invite `bob@example.com` on a project's **Members** page so `bob` can log in too.

**Keycloak admin console**: `http://127.0.0.1:8180` (`admin` / `admin`).

To return to running without login, remove `COMPOSE_FILE` (if set) and wipe volumes (`docker compose down -v`).

## Try the example service account (`ternakdata-agent`)

1. Add subject `a9e47000-0000-4000-8000-000000000001` to a project's **Members** page (or to a share's **Consumers** list) as *"A service account, by its subject at the identity provider"*.
2. Fetch a 5-minute access token with client credentials:

   ```sh
   TOKEN=$(curl -s -u ternakdata-agent:ternakdata-agent-example-secret \
     -d grant_type=client_credentials \
     http://127.0.0.1:8180/realms/ternakdata/protocol/openid-connect/token \
     | sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p')
   ```

3. Call `/api/v1` or `/mcp` with `Authorization: Bearer $TOKEN`:

   ```sh
   curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/shares
   ```

   See [AI Agents & MCP](/agents-and-mcp) for MCP client configuration and `tdk_…` service account tokens.
