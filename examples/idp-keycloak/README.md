# Example: Keycloak as the identity provider

Ternakdata does not manage logins itself. It trusts an **identity provider** (IdP) over
OpenID Connect (OIDC), the same way it would trust a university's or a company's own IdP.
This example runs [Keycloak](https://www.keycloak.org) next to the platform to show the
integration end to end.

Keycloak here is only an example. Nothing in Ternakdata is specific to it: any IdP
that supports the standards listed under [Using another IdP](#using-another-idp) works.

## What it sets up

| Piece | Role |
|---|---|
| Keycloak, realm `ternakdata` | The IdP: users, groups, login page, tokens |
| Client `ternakdata` | The control plane. Logs people in to the console (authorization code + PKCE), and gets its own token for Lakekeeper (client credentials) |
| Client `ternakdata-agent` | An example service account: an AI agent using the MCP server. Its subject is fixed: `a9e47000-0000-4000-8000-000000000001` |
| Users `alice` (group `analysts`) and `bob` (group `data-engineers`) | Password = username. `alice` is the first platform admin (`PLATFORM_ADMINS`); `bob` gets in once invited |
| Lakekeeper | Now requires a token from this IdP on every request |

```text
browser ──login──▶ Keycloak ──code──▶ control plane ──session cookie──▶ browser
agent ──client credentials──▶ Keycloak ──token──▶ agent ──Bearer──▶ /api, /mcp
control plane ──client credentials──▶ Keycloak ──token──▶ control plane ──Bearer──▶ Lakekeeper
```

Everything here is public: the admin password, the client secrets, the user passwords.
Keycloak runs in development mode (HTTP, built-in database). Never use it as it is
outside your own machine.

## Run it

From the repo root:

```sh
docker compose down -v      # Lakekeeper must be bootstrapped with the control plane's token
docker compose -f compose.yaml -f examples/idp-keycloak/compose.yaml up -d
bun run control-plane:migrate
```

To make plain `docker compose` commands (and `bun run infra:*`) include the overlay,
add this to the root `.env`:

```sh
COMPOSE_FILE=compose.yaml:examples/idp-keycloak/compose.yaml
```

Then turn on OIDC in `control-plane/.env`:

```sh
OIDC_ISSUER=http://127.0.0.1:8180/realms/ternakdata
OIDC_CLIENT_ID=ternakdata
OIDC_CLIENT_SECRET=ternakdata-example-secret
OIDC_AUDIENCE=ternakdata-api
PLATFORM_ADMINS=alice@example.com
# Spark (for transformations) reaches Keycloak by its service name inside compose.
OIDC_TOKEN_URL_INTERNAL=http://keycloak:8080/realms/ternakdata/protocol/openid-connect/token
```

Start the control plane, the orchestrator and the console as usual
(`bun run control-plane:dev`, `bun run orchestrator:dev`, `bun run console:dev`), open <http://localhost:5173/console/>, and log in as `alice`.
The console at <http://localhost:8000/console/> (with `CONSOLE_DIR` set) works too.

The Keycloak admin console is at <http://127.0.0.1:8180> (`admin` / `admin`).

Lakekeeper's own UI, at <http://localhost:8181/ui>, logs in through Keycloak too, with
its own public client `lakekeeper-ui`. Two things to know:

- Lakekeeper runs without its authorization backend here (`allowall`), so **anyone who
  can log in at the IdP gets full access to everything in the Lakekeeper UI**, outside
  Ternakdata's own access rules. Treat it as an administrator's tool for development.
- Lakekeeper writes the IdP address into its UI bundle but keeps the file name, and
  browsers cache that file for an hour. After changing the UI's IdP settings, clear the
  browser cache for `localhost:8181` (or use a private window).

To go back to running without login, remove the `OIDC_*` lines (and `COMPOSE_FILE`),
and start the stack without the overlay, again from scratch (`docker compose down -v`).

## Who gets in

Logging in at the IdP is not enough: Ternakdata lets in only **registered users**. The
IdP says who someone is; Ternakdata decides whether they may come in and what they may
do.

1. `alice` logs in first. Her email is in `PLATFORM_ADMINS`, so she is registered then,
   as a platform admin.
2. She creates a project and adds `bob@example.com` on its **Members** page, as owner or
   member. That registers Bob.
3. When `bob` logs in, his verified email matches, and his IdP account is bound to that
   user for good. Before step 2, he gets a "No access" page.

Platform admins also register people, without adding them to a project, on the **Users**
page. The roles:

| Role | Can |
|---|---|
| Platform admin | Register people, manage service accounts and their tokens, create and delete projects, everything in every project |
| Project owner | Manage the project's members (people and service accounts), catalogs and settings, and share its data endpoints |
| Project member | Work with the data in every catalog of the project, and define data endpoints |
| Endpoint consumer | Call the data endpoints shared with them, and nothing else of the project |

A project someone is not a member of does not exist for them, in the console, the API
and the MCP server alike, except for the endpoints it shares with them.

## Use the MCP server or the API as a service account

A service account is a user for an app, a job or an AI agent. It calls with one of two
kinds of token, or both:

| Token | From | Use it when |
|---|---|---|
| Ternakdata token (`tdk_…`) | Its page under **Service accounts**, made by a platform admin | The app should not depend on the IdP, or the IdP is not yours to configure. See [the PostgreSQL source example](../source-postgres/README.md#call-it-with-a-ternakdata-token) |
| IdP token | The IdP, with the app's client credentials | The IdP already manages your apps, or tokens must expire within minutes |

This section uses the IdP token. Add the agent to a project on its **Members** page:
choose "A service account, by its subject at the identity provider", and enter
`a9e47000-0000-4000-8000-000000000001`. Without that, its requests get 403. It is
registered then, and takes its name from its IdP username at its first call.

It gets its own token with client credentials:

```sh
curl -s -u ternakdata-agent:ternakdata-agent-example-secret \
  -d grant_type=client_credentials \
  http://127.0.0.1:8180/realms/ternakdata/protocol/openid-connect/token
```

and sends the `access_token` as `Authorization: Bearer <token>` to `/api/v1/...` or to
`/mcp`. For example, for an MCP client configured with a JSON file:

```json
{
  "mcpServers": {
    "ternakdata": {
      "type": "http",
      "url": "http://127.0.0.1:8000/mcp",
      "headers": { "Authorization": "Bearer <access_token>" }
    }
  }
}
```

Tokens last 5 minutes in this realm. Without a token, `/mcp` answers 401 and points to
`/.well-known/oauth-protected-resource/mcp`, which names the IdP (RFC 9728).

### Call a data endpoint shared with a service account

An app or agent that only needs some answers, not the whole project, can be a consumer
of a data endpoint instead of a member. This follows on from
[the PostgreSQL source example](../source-postgres/README.md#share-it-through-a-data-endpoint),
which publishes `customer-orders` in project `sales`.

As an owner of `sales`, open the endpoint, and under **Consumers** choose "A service
account, by its subject at the identity provider" and enter
`a9e47000-0000-4000-8000-000000000001`. The agent is now registered,
and may call that endpoint and no other. Its project list stays empty.

With a token as above, in `TOKEN`:

```sh
# The endpoints shared with it, and the parameters each takes
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/endpoints

# Call one: JSON, or CSV with format=csv
curl -s -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8000/api/v1/projects/sales/endpoints/customer-orders/data?customer=7&limit=10"
curl -s -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8000/api/v1/projects/sales/endpoints/customer-orders/data?customer=7&format=csv"
```

Over MCP, the same is `list_shared_endpoints` and `call_endpoint`, which takes the
values as JSON:

```json
{
  "project": "sales",
  "endpoint": "customer-orders",
  "parameters": { "customer": 7, "since": "2026-11-01" },
  "max_rows": 10
}
```

Anything else of `sales`, such as the endpoint's query, its tables or `run_query`,
answers "Project 'sales' not found", as for any project the agent is not in. Removing
the agent from the endpoint's consumers takes its access away at once.

## How the pieces trust each other

- **Issuer.** A token says who issued it (`iss`), and Keycloak puts in the address it
  was asked at. Browsers and the control plane use `http://127.0.0.1:8180`; Lakekeeper,
  inside compose, uses `http://keycloak:8080`. Lakekeeper is told to trust both
  (`LAKEKEEPER__OPENID_ADDITIONAL_ISSUERS`). Mismatched issuers are the most common
  reason an OIDC setup rejects valid-looking tokens.
- **Audience.** A token also says who it is for (`aud`). The control plane's token
  carries `lakekeeper`; the agent's token carries `ternakdata-api`, which the control
  plane requires (`OIDC_AUDIENCE`). Neither works where the other is meant to be used.
- **Groups.** Keycloak adds a `groups` claim with the user's group names
  (`OIDC_GROUPS_CLAIM`). The IdP only says who someone is and what groups they are in;
  what they may do is decided by Ternakdata.

## Using another IdP

Ternakdata only needs what any OIDC IdP offers. Set it up with:

1. **Discovery** at `<issuer>/.well-known/openid-configuration`.
2. **A confidential client** for the control plane, with:
   - the authorization code flow, with PKCE (S256);
   - client credentials, for the control plane's own token to Lakekeeper;
   - redirect URI `https://<your host>/auth/callback`;
   - post-logout redirect URI `https://<your host>/console/`.
3. **A groups claim** in ID tokens, or set `OIDC_GROUPS_CLAIM` to the claim your IdP uses.
4. **An audience for the API** (`OIDC_AUDIENCE`) on tokens that service accounts and scripts get.
   It must differ from the client id.
5. **An audience for Lakekeeper** on the control plane's own token. If your IdP picks
   the audience from a scope (Entra ID does), set `LAKEKEEPER_TOKEN_SCOPE`, for example
   `api://<lakekeeper app>/.default`.

Then point `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` and `OIDC_AUDIENCE` at
it, and Lakekeeper's `LAKEKEEPER__OPENID_PROVIDER_URI` and `LAKEKEEPER__OPENID_AUDIENCE`.
