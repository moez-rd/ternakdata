# Keycloak IdP

Runs [Keycloak](https://www.keycloak.org) alongside Ternakdata to demonstrate OpenID Connect login, user admission, and service account OAuth2 client credentials end to end. Source files live in [`examples/idp-keycloak`](https://github.com/moez-rd/ternakdata/tree/main/examples/idp-keycloak).

For how authentication, roles and other IdPs work in general, see [Authentication & Users](/authentication) and [AI Agents & MCP](/agents-and-mcp).

## What it sets up

| Piece | Role |
|---|---|
| Keycloak, realm `ternakdata` | IdP with pre-imported users, groups and clients ([`realm.json`](https://github.com/moez-rd/ternakdata/blob/main/examples/idp-keycloak/realm.json)) |
| Client `ternakdata` | The control plane (`ternakdata-example-secret`): console login (PKCE) and Lakekeeper tokens (client credentials) |
| Client `ternakdata-agent` | Example service account (`ternakdata-agent-example-secret`), fixed subject `a9e47000-0000-4000-8000-000000000001` |
| Users `alice` (`analysts`) and `bob` (`data-engineers`) | Password equals username (`alice@example.com`, `bob@example.com`) |
| Lakekeeper | Requires a valid token from this IdP on every request |

Everything here uses public credentials and development mode (HTTP, in-memory database). Do not use it outside your local machine.

## Run it

From the repo root:

```sh
docker compose down -v      # Lakekeeper must be bootstrapped with the control plane's token
docker compose -f compose.yaml -f examples/idp-keycloak/compose.yaml up -d
```

The overlay configures Keycloak, Lakekeeper, and the control plane (`OIDC_*` and `PLATFORM_ADMINS=alice@example.com`) automatically. To include the overlay in plain `docker compose` commands (and `bun run up`/`down`), add to the root `.env`:

```sh
COMPOSE_FILE=compose.yaml:examples/idp-keycloak/compose.yaml
```

Open `http://localhost:8000/console/` and log in as `alice`. Invite `bob@example.com` on a project's **Members** page so `bob` can log in too.

- **Keycloak admin console**: `http://127.0.0.1:8180` (`admin` / `admin`).
- **Lakekeeper UI**: `http://localhost:8181/ui` (client `lakekeeper-ui`). Because Lakekeeper runs with `allowall` authorization here, anyone who can sign in at Keycloak gets full access in Lakekeeper's own UI; clear browser cache for `localhost:8181` after changing IdP settings.

To return to running without login, remove `COMPOSE_FILE` (if set) and wipe volumes (`docker compose down -v`).

## Try the example service account (`ternakdata-agent`)

1. Add subject `a9e47000-0000-4000-8000-000000000001` to a project's **Members** page (or to an endpoint's **Consumers** list) as *"A service account, by its subject at the identity provider"*.
2. Fetch a 5-minute access token with client credentials:

   ```sh
   TOKEN=$(curl -s -u ternakdata-agent:ternakdata-agent-example-secret \
     -d grant_type=client_credentials \
     http://127.0.0.1:8180/realms/ternakdata/protocol/openid-connect/token \
     | sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p')
   ```

3. Call `/api/v1` or `/mcp` with `Authorization: Bearer $TOKEN`:

   ```sh
   curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/endpoints
   ```

   See [AI Agents & MCP](/agents-and-mcp) for MCP client configuration and `tdk_…` service account tokens.
