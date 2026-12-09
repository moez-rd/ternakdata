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
| **IdP access token** | `Authorization: Bearer <jwt>` | Service accounts and apps using OIDC `client_credentials` (`aud` must match `OIDC_AUDIENCE`) |
| **Browser session** | Session cookie from `/auth/login` | The web console (state-changing requests validate same-origin `Origin` / `Referer`) |
| **Local dev mode** | *(none, when `OIDC_ISSUER` is unset)* | Acts as the local platform admin |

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
| `GET, POST /api/v1/service-accounts` | Platform admin | List or create service accounts |
| `GET, PATCH, DELETE /api/v1/service-accounts/{account_id}` | Platform admin | Inspect, update or delete a service account |
| `GET, POST /api/v1/service-accounts/{account_id}/tokens` | Platform admin | List tokens or issue a new `tdk_…` token |
| `DELETE /api/v1/service-accounts/{account_id}/tokens/{token_id}` | Platform admin | Revoke a token immediately |
| `GET /api/v1/endpoints` | Any signed-in | List data endpoints explicitly shared with the caller |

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
| `POST /api/v1/projects/{project}/members` | Owner | Add a person (by email) or service account (by name or subject) |
| `PATCH, DELETE /api/v1/projects/{project}/members/{user_id}` | Owner | Change member role (`owner` / `member`) or remove member |
| `GET /api/v1/projects/{project}/catalogs` | Member | List catalogs in the project |
| `POST /api/v1/projects/{project}/catalogs` | Owner | Create a catalog (Lakekeeper warehouse + RustFS bucket) |
| `GET /api/v1/projects/{project}/catalogs/{slug}` | Member | Get catalog details |
| `PATCH, DELETE /api/v1/projects/{project}/catalogs/{slug}` | Owner | Rename or delete an empty catalog |
| `POST /api/v1/projects/{project}/catalogs/{slug}/retry` | Owner | Retry provisioning for a failed catalog |
| `GET /api/v1/projects/{project}/catalogs/{slug}/namespaces` | Member | List Iceberg namespaces (`?parent=a.b` for nested levels) |
| `GET /api/v1/projects/{project}/catalogs/{slug}/tables` | Member | List tables in `?namespace=a.b` |
| `GET /api/v1/projects/{project}/catalogs/{slug}/tables/{table}` | Member | Describe table schema, partitioning and current snapshot (`?namespace=a.b`) |

### Connections, pipelines, transformations & jobs

| Method & Path | Role | Purpose |
|---|---|---|
| `GET, POST /api/v1/projects/{project}/connections` | Member | List or create `postgres` / `rest_api` connections |
| `GET, PATCH, DELETE /api/v1/projects/{project}/connections/{slug}` | Member | Inspect, update or delete a connection |
| `POST /api/v1/projects/{project}/connections/{slug}/test` | Member | Test connectivity to the source |
| `GET /api/v1/projects/{project}/connections/{slug}/tables` | Member | Discover tables, columns and primary keys of a PostgreSQL source (`?schema=public`) |
| `POST /api/v1/projects/{project}/connections/{slug}/sample` | Member | Fetch a preview page from a REST API resource |
| `GET, POST /api/v1/projects/{project}/pipelines` | Member | List or create pipelines |
| `GET, PATCH, DELETE /api/v1/projects/{project}/pipelines/{slug}` | Member | Inspect, update or delete a pipeline |
| `GET, POST /api/v1/projects/{project}/pipelines/{slug}/runs` | Member | List runs or queue a pipeline run (`202 Accepted`) |
| `GET /api/v1/projects/{project}/pipelines/{slug}/runs/{run_id}` | Member | Get run status and table row counts |
| `POST /api/v1/projects/{project}/pipelines/{slug}/runs/{run_id}/cancel` | Member | Request cancellation of a queued or running run |
| `GET /api/v1/projects/{project}/pipelines/{slug}/runs/{run_id}/logs` | Member | Stream incremental log chunks (`?after=<seq>`) |
| `GET, POST /api/v1/projects/{project}/transformations` | Member | List or create dbt transformations |
| `GET, PATCH, DELETE /api/v1/projects/{project}/transformations/{slug}` | Member | Inspect, update or delete a transformation |
| `GET, POST /api/v1/projects/{project}/transformations/{slug}/runs` | Member | List runs or queue a transformation run (`202 Accepted`) |
| `GET /api/v1/projects/{project}/transformations/{slug}/runs/{run_id}` | Member | Get run status, commit SHA and dbt node results |
| `POST /api/v1/projects/{project}/transformations/{slug}/runs/{run_id}/cancel` | Member | Cancel a transformation run |
| `GET /api/v1/projects/{project}/transformations/{slug}/runs/{run_id}/logs` | Member | Read transformation run log chunks (`?after=<seq>`) |
| `GET, POST /api/v1/projects/{project}/jobs` | Member | List or create scheduled / `after`-triggered jobs |
| `GET, PATCH, DELETE /api/v1/projects/{project}/jobs/{slug}` | Member | Inspect, update (including `enabled`) or delete a job |
| `GET /api/v1/projects/{project}/jobs/{slug}/runs` | Member | List runs triggered by this job |

### Queries & data endpoints

| Method & Path | Role | Purpose |
|---|---|---|
| `POST /api/v1/projects/{project}/query` | Member | Execute a read-only Spark SQL query (`{"sql": "…", "max_rows": 1000}`) |
| `GET, POST /api/v1/projects/{project}/endpoints` | Member | List or create parameterized data endpoints |
| `GET, PATCH, DELETE /api/v1/projects/{project}/endpoints/{slug}` | Member | Inspect, update or delete an endpoint |
| `GET /api/v1/projects/{project}/endpoints/{slug}/consumers` | Owner | List external consumers granted access to the endpoint |
| `POST /api/v1/projects/{project}/endpoints/{slug}/consumers` | Owner | Share the endpoint with a person or service account |
| `DELETE /api/v1/projects/{project}/endpoints/{slug}/consumers/{user_id}` | Owner | Revoke a consumer's access to the endpoint |
| `GET /api/v1/projects/{project}/endpoints/{slug}/data` | Member or consumer | Call the endpoint (`?<param>=<value>&limit=<n>&format=json\|csv`) |
