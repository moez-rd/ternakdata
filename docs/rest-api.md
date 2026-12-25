# REST API

The control plane serves its JSON REST API under `/api/v1` (default
`http://127.0.0.1:8000/api/v1`).

Every endpoint, with its parameters, bodies and answers, is in the [API reference](/api). A
running control plane serves the same as interactive documentation at `/docs`, where requests
can be tried, and as the raw OpenAPI 3.1 schema at `/openapi.json`.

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
| `404` | Resource does not exist, the caller is not a member of the project, or [may not read](./projects-and-catalogs.md#grants) the catalog, namespace, table or volume |
| `409` | Name already taken (`field` says which one), non-empty catalog/project deletion, target state conflict, a disabled run-as account, or a backup asked for while [none can start](./backup.md#in-the-api) |
| `422` | Request body failed schema validation |
| `502` / `504` | Upstream service (Lakekeeper, RustFS, Spark Connect or data source) failed or timed out |

## Who may call what

The [API reference](/api) lists every endpoint; this is who may call it.

| Endpoints | Role |
|---|---|
| A project's own: reading it, queueing runs with default parameters, running jobs, cancelling runs, querying, adding workspaces and writing files in the shared ones | Member |
| Reading catalogs, namespaces, tables, volumes and files | Member with a [`read` grant](./projects-and-catalogs.md#grants) |
| Uploading and deleting files of a volume; creating, renaming and deleting volumes; creating and deleting namespaces | Member with a `write` grant on the volume; on its namespace; on what holds the namespace |
| Queueing a target's runs with other parameters, or a job's with other values for its script, publishing a transformation or a job's script, a run's log, output and other [details](./jobs-and-runs.md#run-details) | Member with [use permission](./jobs-and-runs.md#use-permission) on the run-as account |
| A project's own: creating, changing and deleting anything in it; publishing a Python ingestion; its service accounts' tokens and who may use them; reading and changing its grants and groups; testing a connection and reading its source's objects or a sample | Owner |
| Projects (create, delete), users, MCP clients, Lakekeeper tokens, [backups](./backup.md#in-the-api), the [version](./configuration.md#ternakdata-version) | Platform admin |
| Renaming and deleting an added shared workspace | Who added it, or an owner |
| The caller's private workspaces and their files | Their member alone, not even a platform admin |
| `me`, the projects and collections of the caller, connected apps, connectors, sharing protocols, workspace file types, orchestrators | Any signed-in |
| An endpoint's `data` | Member of its project, or a consumer of a collection that holds it |
| `authorizations/{id}` | The person signing in |
| `health` | Anyone |

A platform admin may also call every project's endpoints, as an owner, but for the members'
private workspaces. A caller who is not a member of a project gets `404` for it.
