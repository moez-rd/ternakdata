# AI Agents & MCP

Ternakdata includes a built-in [Model Context Protocol (MCP)](https://modelcontextprotocol.io)
server at `/mcp` (Streamable HTTP) alongside the REST API, and **service accounts** for
giving AI agents, dashboards and backend scripts least-privilege access.

## Service accounts and tokens

A **service account** is a non-human user identity with a unique lowercase name (for
example `finance-dashboard` or `analyst-agent`). It holds project memberships or
[consumer](./data-sharing.md#consumers) grants just
like a person, and authenticates with either—or both—of two token types:

| Token kind | Issued by | Best when |
|---|---|---|
| **Ternakdata token (`tdk_…`)** | Platform admin on **Service accounts** → `<account>` → **Create token** | Apps or agents should not depend on an external IdP, or you run without OIDC |
| **IdP bearer token** | Your OIDC identity provider (`client_credentials` grant) | Your IdP already manages machine clients and short-lived tokens |

### Ternakdata tokens (`tdk_…`)

- Shown **only once** at creation. Ternakdata stores only the token's SHA-256 hash and
  checks it on every request, so revoking a token on the service account's page takes
  effect immediately.
- Optional expiration timestamp (`expires_at`).
- Works even when OIDC login is turned off: requests without a token act as the local
  admin, while requests carrying `Authorization: Bearer tdk_…` act strictly with that
  service account's permissions.
- Issue a separate token per application or agent so you can rotate or revoke one without
  disrupting others.

### IdP client-credentials tokens

- Bind a service account to an IdP client's `sub` claim (either when creating the service
  account under **Service accounts**, or when adding it by subject under a project's
  **Members** or a share's **Consumers**).
- The token issued by the IdP must carry the API audience configured in `OIDC_AUDIENCE`.

## Connecting an MCP client

The MCP server runs on the control plane at `/mcp` over **stateless Streamable HTTP**.

Configure any Streamable-HTTP MCP client (such as Claude Code, Cursor, Antigravity or
custom MCP SDK clients) with `Authorization: Bearer <token>`:

```json
{
  "mcpServers": {
    "ternakdata": {
      "type": "http",
      "url": "http://127.0.0.1:8000/mcp",
      "headers": {
        "Authorization": "Bearer tdk_..."
      }
    }
  }
}
```

When OIDC is enabled and a client calls `/mcp` without a token, Ternakdata responds `401`
with a `WWW-Authenticate` header pointing to
`/.well-known/oauth-protected-resource/mcp` (RFC 9728), advertising the OIDC issuer. When
exposing `/mcp` under a custom domain behind a reverse proxy, add that hostname to
`ALLOWED_HOSTS` in [`.env`](./configuration.md#services-and-network).

## Available MCP tools

Every tool runs with the caller's exact permissions. Only `run_ingestion` triggers work;
no MCP tool can alter schemas, connections, ingestions, shares or access grants.

| Tool | Access needed | What it does |
|---|---|---|
| `list_projects` | Member | Lists projects the caller belongs to |
| `list_catalogs` | Member | Lists catalogs in a project and their status |
| `list_namespaces` | Member | Lists top-level or child Iceberg namespaces in a catalog |
| `list_tables` | Member | Lists tables directly inside a namespace |
| `describe_table` | Member | Returns columns, partitioning, properties and latest Iceberg snapshot |
| `run_query` | Member | Executes one read-only Spark SQL query (`SELECT` / `WITH … SELECT`), up to `max_rows` (default `100`, max `10,000`) |
| `list_shares` | Member | Lists a project's [shares](./data-sharing.md) with their query endpoints |
| `list_shared_with_me` | Consumer | Lists the shares given to the caller, in any project, with their query endpoints |
| `call_endpoint` | Consumer or member | Calls a query endpoint of a share (`project`, `share`, `endpoint`) with typed JSON `parameters` and optional `max_rows`. The share must enable HTTP |
| `list_ingestions` | Member | Lists ingestions in a project, their sources and target `catalog.namespace` |
| `run_ingestion` | Member | Queues an ingestion run to refresh its tables; returns the queued run ID immediately |
| `list_runs` | Member | Lists an ingestion's latest runs (`queued`, `running`, `succeeded`, `failed`) and rows written |

### Recommended agent patterns

- **Restricted business assistant (consumer)**: Create a service account, do
  *not* add it as a project member, and make it a consumer of a share of curated query
  endpoints. The agent calls `list_shared_with_me` and `call_endpoint` with typed
  parameters and cannot run arbitrary SQL or inspect raw tables.
- **Data analyst agent (project member)**: Add the service account as a project member so
  it can discover schemas (`list_catalogs` → `list_namespaces` → `list_tables` →
  `describe_table`), run ad-hoc Spark SQL (`run_query`), and trigger refreshes
  (`run_ingestion` → `list_runs`).
