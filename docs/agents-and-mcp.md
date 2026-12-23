# AI Agents & MCP

Ternakdata includes a built-in [Model Context Protocol (MCP)](https://modelcontextprotocol.io)
server at `/mcp` (Streamable HTTP) alongside the REST API. Two kinds of caller use it:

| Caller | Gets in with | Acts as |
|---|---|---|
| A person's AI agent (Claude Code, Cursor, …) | Signing in through Ternakdata: `tdo_…` tokens | That person, with their access |
| An app, script or scheduled job | A service account token: `tdk_…` | The service account |

Without an IdP (`OIDC_ISSUER` unset) there is no sign-in: a request without a token acts as
the local platform admin, and a `tdk_…` token as its service account.

## Signing an agent in

Configure the MCP client with the URL only:

```json
{
  "mcpServers": {
    "ternakdata": {
      "type": "http",
      "url": "http://127.0.0.1:8000/mcp"
    }
  }
}
```

The control plane is the OAuth 2.1 authorization server of its MCP server:

1. The agent calls `/mcp` without a token. The answer is `401` with
   `WWW-Authenticate: Bearer resource_metadata="…/.well-known/oauth-protected-resource/mcp", scope="mcp"`.
2. That document (RFC 9728) names Ternakdata itself as the authorization server; its
   metadata is at `/.well-known/oauth-authorization-server` (RFC 8414).
3. The agent opens the browser at `/oauth/authorize`: authorization code with PKCE
   (`S256`), `resource` set to the `/mcp` URL (RFC 8707), scope `mcp`. The person logs in
   at the IdP if they have no console session. The IdP's tokens never leave the control
   plane.
4. The console asks the person to **Connect** the app or **Cancel**. The answer is
   remembered per person and app; `prompt=consent` asks again.
5. The browser goes back to the agent with the code, `state` and `iss` (RFC 9207). The
   agent trades the code at `/oauth/token` for an access and a refresh token.

The authorization server's addresses follow the URL the agent used, so the agent must use
the address people use. Behind a reverse proxy, add its hostname to `ALLOWED_HOSTS` and the
proxy to `FORWARDED_ALLOW_IPS` ([configuration](./configuration.md#services-and-network)).

### Clients

There is no Dynamic Client Registration. An agent is one of:

| Client | Its client ID | Setup |
|---|---|---|
| **Client ID Metadata Document** | The HTTPS URL of a JSON document the app publishes, with `client_id` (that same URL), `client_name` and `redirect_uris` | None |
| **Registered MCP client** | A UUID from the console's **MCP clients** page | A platform admin registers its name and redirect URIs, and the app is configured with the client ID |

- Every client is public: no secret, PKCE instead.
- Redirect URIs match exactly. On loopback (`http://127.0.0.1`, `http://[::1]`,
  `http://localhost`) any port matches, for apps that listen on a free port (RFC 8252).
- Metadata documents are fetched from public addresses only, within 5 seconds and 5 KiB,
  and kept for 10 minutes. The consent page shows the host that serves the document,
  since the app names itself.

### Tokens

| Token | Lasts | |
|---|---|---|
| Access (`tdo_…`) | 1 hour | Accepted by `/mcp` only, at the URL it was issued for |
| Refresh (`tdr_…`) | 30 days unused | Replaced at each use. A refresh token used twice signs the app out |

- Opaque, and stored as SHA-256 hashes, so revoking works at once.
- The console's **Connected apps** page lists a person's agents; **Disconnect** revokes
  their tokens, and the next sign-in asks again. Removing a user removes their agents.

## Service accounts

A **service account** is a non-human user of one project, with a lowercase name unique in it
(for example `finance-dashboard`). Project owners create it on the project's **Service
accounts** page. It is a member of its project for as long as it exists, never an owner. It
reaches no data until an owner gives it a [grant](./projects-and-catalogs.md#grants), and
may read the [collections](./data-sharing.md#consumers) given to it. [Ingestions and
transformations](./jobs-and-runs.md#run-as-account) and
[query endpoints](./data-sharing.md#run-as-account) run as one; its page lists those that run
as it, and until they run as another it cannot be deleted. Its page also shows who has
[use permission](./jobs-and-runs.md#use-permission) on it.

It also calls `/api/v1` and `/mcp`, with tokens (`tdk_…`) the owners create on its page:

- Shown **only once**. Ternakdata stores only the token's SHA-256 hash and checks it on
  every request, so revoking a token takes effect immediately.
- Optional expiry: 30 days, 90 days, 1 year or never.
- Works without an IdP too.
- Issue one token per app so you can revoke one without the others.
- After a leak, owners can **disable** the account in its ⋯ menu: all its tokens are refused
  from the next request, nothing runs as it, and nothing is deleted. Once it is enabled again, those not revoked
  or expired work again.

```json
{
  "mcpServers": {
    "ternakdata": {
      "type": "http",
      "url": "http://127.0.0.1:8000/mcp",
      "headers": { "Authorization": "Bearer tdk_..." }
    }
  }
}
```

## Available MCP tools

Every tool runs with the caller's exact permissions. Only `run_ingestion` triggers work;
no MCP tool can alter schemas, connections, ingestions, endpoints,
collections, groups or grants. The tools that list and describe catalogs, namespaces and tables
show only what the caller [may read](./projects-and-catalogs.md#grants).

| Tool | Access needed | What it does |
|---|---|---|
| `list_projects` | Member | Lists projects the caller belongs to |
| `list_catalogs` | Member | Lists catalogs in a project and their status |
| `list_namespaces` | Member | Lists top-level or child Iceberg namespaces in a catalog |
| `list_tables` | Member | Lists tables directly inside a namespace |
| `describe_table` | Member | Returns columns, partitioning, properties and latest Iceberg snapshot |
| `run_query` | Member | Executes one read-only Spark SQL query (`SELECT` / `WITH … SELECT`), up to `max_rows` (default `100`, max `10,000`) |
| `list_endpoints` | Member | Lists a project's [query endpoints](./data-sharing.md) |
| `list_collections` | Member | Lists a project's collections with their query endpoints |
| `list_shared_with_me` | Consumer | Lists the collections given to the caller, in any project, with their query endpoints |
| `call_endpoint` | Consumer or member | Calls a query endpoint (`project`, `endpoint`) with typed JSON `parameters` and optional `max_rows`. For a consumer, a collection given to them must hold it and enable HTTP |
| `list_ingestions` | Member | Lists ingestions in a project, their sources and target `catalog.namespace` |
| `run_ingestion` | Member | Queues an ingestion run with the default parameters; returns the queued run ID immediately |
| `list_runs` | Member | Lists an ingestion's latest runs (`queued`, `running`, `succeeded`, `failed`), and to callers who see the [runs' details](./jobs-and-runs.md#run-details) the rows written and errors |

### Recommended agent patterns

- **Business assistant**: a person who is only a consumer of a collection of curated query
  endpoints connects their agent. It calls `list_shared_with_me` and `call_endpoint` with
  typed parameters, and cannot run arbitrary SQL or inspect raw tables. For an unattended
  one, make a service account the consumer instead.
- **Data analyst agent**: a project member's agent discovers schemas (`list_catalogs` →
  `list_namespaces` → `list_tables` → `describe_table`), runs ad-hoc Spark SQL
  (`run_query`), and triggers refreshes (`run_ingestion` → `list_runs`).
