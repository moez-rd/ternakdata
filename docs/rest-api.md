# REST API

The control plane serves its JSON REST API under `/api/v1` (default
`http://127.0.0.1:8000/api/v1`).

A running control plane exposes interactive OpenAPI documentation at `/docs` and the raw
OpenAPI 3.1 schema at `/openapi.json`.

## Authentication

Every `/api/v1` endpoint except `GET /api/v1/health` authenticates the caller using one of:

| Method | Header / Cookie | Used by |
|---|---|---|
| **Ternakdata token** | `Authorization: Bearer tdk_…` | Service accounts, scripts, dashboards (works with or without OIDC) |
| **Browser session** | Session cookie from `/auth/login` | The web console (state-changing requests validate same-origin `Origin` / `Referer`) |
| **Local dev mode** | *(none, when `OIDC_ISSUER` is unset)* | Acts as the local platform admin |

Other bearer tokens are refused (`401`), the IdP's included. Agents' `tdo_…` tokens work at
[`/mcp`](./agents-and-mcp.md#tokens) only.

## Errors

Errors return standard HTTP status codes with a JSON `detail` message:

```json
{
  "detail": "Catalog 'lab' still holds namespaces or tables. Drop them first."
}
```

| Status | Meaning |
|---|---|
| `400` | Invalid query argument, SQL statement or endpoint parameter value |
| `401` | Missing, expired or invalid token / session |
| `403` | Caller lacks permission for the operation (or user is not registered) |
| `404` | Resource does not exist, or caller is not a member of the project |
| `409` | Slug conflict, non-empty catalog/project deletion, or target state conflict |
| `422` | Request body failed schema validation |
| `502` / `504` | Upstream service (Lakekeeper, RustFS, Spark Connect or data source) failed or timed out |

## Endpoints summary

### Platform & identity

| Method & Path | Role | Purpose |
|---|---|---|
| `GET /api/v1/health` | Public | Health check |
| `GET /api/v1/me` | Any signed-in | Current caller's identity and `is_platform_admin` flag |
| `GET /api/v1/orchestrators` | Any signed-in | Active orchestrator instances seen in the last 30 seconds |
| `GET, POST /api/v1/users` | Platform admin | List or register people |
| `PATCH, DELETE /api/v1/users/{user_id}` | Platform admin | Toggle `is_platform_admin` or delete a user |
| `POST /api/v1/catalog-server/tokens` | Platform admin | A 15-minute Lakekeeper token for [debugging](./authentication.md#debugging-lakekeeper) |
| `GET, POST /api/v1/service-accounts` | Platform admin | List or create service accounts |
| `GET, PATCH, DELETE /api/v1/service-accounts/{account_id}` | Platform admin | Inspect, update or delete a service account |
| `GET, POST /api/v1/service-accounts/{account_id}/tokens` | Platform admin | List tokens or issue a new `tdk_…` token |
| `DELETE /api/v1/service-accounts/{account_id}/tokens/{token_id}` | Platform admin | Revoke a token immediately |
| `GET, POST /api/v1/authorizations/{authorization_id}` | The person signing in | An agent's sign-in request; answer it (`{"allow": true}`) to get the URL back to the agent |
| `GET /api/v1/connected-apps` | Any signed-in | The caller's [connected apps](./agents-and-mcp.md#tokens) |
| `DELETE /api/v1/connected-apps/{app_id}` | Any signed-in | Disconnect one of them: its tokens stop working at once |
| `GET, POST /api/v1/mcp-clients` | Platform admin | List or register [MCP clients](./agents-and-mcp.md#clients) |
| `DELETE /api/v1/mcp-clients/{client_id}` | Platform admin | Delete one, with every connected app that uses it |
| `GET /api/v1/shares` | Any signed-in | List the shares given to the caller as a consumer, with their query endpoints |
| `GET /api/v1/sharing-protocols` | Any signed-in | List the protocols a share may enable |

### Projects, members & catalogs

| Method & Path | Role | Purpose |
|---|---|---|
| `GET /api/v1/projects` | Any signed-in | List projects the caller is a member of (all projects for platform admins) |
| `POST /api/v1/projects` | Platform admin | Create a project |
| `GET /api/v1/projects/{slug}` | Member | Get project details |
| `PATCH /api/v1/projects/{slug}` | Owner | Update project display name |
| `POST /api/v1/projects/{slug}/retry` | Owner | Retry Lakekeeper provisioning for a failed project |
| `DELETE /api/v1/projects/{slug}` | Platform admin | Delete a project (once all its catalogs are deleted) |
| `GET /api/v1/projects/{project}/members` | Member | List project members |
| `POST /api/v1/projects/{project}/members` | Owner | Add a person (by email) or service account (by name) |
| `PATCH, DELETE /api/v1/projects/{project}/members/{user_id}` | Owner | Change member role (`owner` / `member`) or remove member |
| `GET /api/v1/projects/{project}/catalogs` | Member | List catalogs in the project |
| `POST /api/v1/projects/{project}/catalogs` | Owner | Create a catalog (Lakekeeper warehouse + RustFS bucket) |
| `GET /api/v1/projects/{project}/catalogs/{slug}` | Member | Get catalog details |
| `PATCH, DELETE /api/v1/projects/{project}/catalogs/{slug}` | Owner | Rename or delete an empty catalog |
| `POST /api/v1/projects/{project}/catalogs/{slug}/retry` | Owner | Retry provisioning for a failed catalog |
| `GET /api/v1/projects/{project}/catalogs/{slug}/namespaces` | Member | List Iceberg namespaces (`?parent=a.b` for nested levels) |
| `GET /api/v1/projects/{project}/catalogs/{slug}/tables` | Member | List tables in `?namespace=a.b` |
| `GET /api/v1/projects/{project}/catalogs/{slug}/tables/{table}` | Member | Describe table schema, partitioning and current snapshot (`?namespace=a.b`) |

### Connections, ingestions, transformations, jobs & runs

| Method & Path | Role | Purpose |
|---|---|---|
| `GET /api/v1/connectors` | Any signed-in | Kinds of connection: capabilities and the JSON Schemas of their settings and source |
| `GET /api/v1/projects/{project}/connections` | Member | List connections |
| `POST /api/v1/projects/{project}/connections` | Owner | Create a connection of a kind |
| `GET /api/v1/projects/{project}/connections/{slug}` | Member | Inspect a connection (without secrets) |
| `PATCH, DELETE /api/v1/projects/{project}/connections/{slug}` | Owner | Update or delete a connection |
| `POST /api/v1/projects/{project}/connections/{slug}/test` | Owner | Test connectivity to the source |
| `GET /api/v1/projects/{project}/connections/{slug}/objects` | Owner | Tables, columns and primary keys, within `?scope=` (a PostgreSQL schema). Kinds with `list_objects` |
| `POST /api/v1/projects/{project}/connections/{slug}/sample` | Owner | The first page of an `item` (a REST API resource; a child one with its `parent`). Kinds with `sample` |
| `GET /api/v1/projects/{project}/ingestions` | Member | List ingestions |
| `POST /api/v1/projects/{project}/ingestions` | Owner | Create an ingestion |
| `GET /api/v1/projects/{project}/ingestions/{slug}` | Member | Inspect an ingestion |
| `PATCH, DELETE /api/v1/projects/{project}/ingestions/{slug}` | Owner | Update or delete an ingestion |
| `GET, POST /api/v1/projects/{project}/ingestions/{slug}/runs` | Member | List runs or queue an ingestion run (`202 Accepted`) |
| `GET /api/v1/projects/{project}/transformations` | Member | List dbt transformations |
| `POST /api/v1/projects/{project}/transformations` | Owner | Create a dbt transformation |
| `GET /api/v1/projects/{project}/transformations/{slug}` | Member | Inspect a transformation |
| `PATCH, DELETE /api/v1/projects/{project}/transformations/{slug}` | Owner | Update or delete a transformation |
| `GET, POST /api/v1/projects/{project}/transformations/{slug}/runs` | Member | List runs or queue a transformation run (`202 Accepted`) |
| `GET /api/v1/projects/{project}/jobs` | Member | List scheduled / `after`-triggered jobs |
| `POST /api/v1/projects/{project}/jobs` | Owner | Create a job for a target (`{"kind": "…", "slug": "…"}`) |
| `GET /api/v1/projects/{project}/jobs/{slug}` | Member | Inspect a job |
| `PATCH, DELETE /api/v1/projects/{project}/jobs/{slug}` | Owner | Update (including `enabled`) or delete a job |
| `GET, POST /api/v1/projects/{project}/jobs/{slug}/runs` | Member | List runs of this job or queue one now (`202 Accepted`) |
| `GET /api/v1/projects/{project}/runs` | Member | List runs across the project (`?kind=…&target=…`) |
| `GET /api/v1/projects/{project}/runs/{run_id}` | Member | Get run status, table row counts, commit SHA and dbt node results |
| `POST /api/v1/projects/{project}/runs/{run_id}/cancel` | Member | Request cancellation of a queued or running run |
| `GET /api/v1/projects/{project}/runs/{run_id}/logs` | Member | Stream incremental log chunks (`?after=<seq>`) |

### Query & data sharing

| Method & Path | Role | Purpose |
|---|---|---|
| `POST /api/v1/projects/{project}/query` | Member | Execute a read-only Spark SQL query (`{"sql": "…", "max_rows": 1000}`) |
| `GET /api/v1/projects/{project}/shares` | Member | List the project's shares |
| `POST /api/v1/projects/{project}/shares` | Owner | Create a share (`slug`, `display_name`, `description`, `protocols`) |
| `GET /api/v1/projects/{project}/shares/{share}` | Member | Inspect a share |
| `PATCH, DELETE /api/v1/projects/{project}/shares/{share}` | Owner | Update or delete a share, with its endpoints |
| `GET /api/v1/projects/{project}/shares/{share}/consumers` | Member | List the share's consumers |
| `POST /api/v1/projects/{project}/shares/{share}/consumers` | Owner | Give the share to a person or service account |
| `DELETE /api/v1/projects/{project}/shares/{share}/consumers/{user_id}` | Owner | Take the share away from a consumer |
| `GET /api/v1/projects/{project}/shares/{share}/endpoints` | Member | List the share's query endpoints |
| `POST /api/v1/projects/{project}/shares/{share}/endpoints` | Owner | Create a query endpoint |
| `GET /api/v1/projects/{project}/shares/{share}/endpoints/{endpoint}` | Member | Inspect an endpoint and its SQL query |
| `PATCH, DELETE /api/v1/projects/{project}/shares/{share}/endpoints/{endpoint}` | Owner | Update or delete an endpoint |
| `GET /api/v1/projects/{project}/shares/{share}/endpoints/{endpoint}/data` | Member or consumer | Call the endpoint over HTTP (`?<param>=<value>&limit=<n>&format=json\|csv`); `403` if the share does not enable HTTP |
