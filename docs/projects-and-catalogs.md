# Projects & Catalogs

Every resource in Ternakdata—catalogs, connections, ingestions, transformations, jobs,
queries and query endpoints—belongs to a **project**.

## Data hierarchy

![Project, catalog, namespace, table](./images/hierarchy.svg)

| Level | What it is | How it is addressed |
|---|---|---|
| **Project** | An isolated workspace with its own members, catalogs, ingestions and jobs. Maps 1:1 to a Lakekeeper project | By slug in URLs and tools (`sales`) |
| **Catalog** | An Iceberg warehouse in Lakekeeper with its own S3 bucket in RustFS (`ternakdata-<id>`) | First part of a SQL table name (`lab`) |
| **Namespace** | An Iceberg namespace inside a catalog (what Spark SQL and dbt call a schema). Can be nested | Middle part of a SQL table name (`shop_raw`, or `bronze.crm`) |
| **Table / View** | An Apache Iceberg table (format v2, Parquet) or SQL view | `catalog.namespace.table` (`lab.shop_raw.orders`) |

Projects and catalogs have a **slug** (`lowercase-letters-digits-hyphens`), fixed at
creation, and a **display name** that can be changed later.

### Provisioning and deletion

- Creating a project or catalog sets up its counterpart in Lakekeeper (and its RustFS
  bucket for a catalog). If Lakekeeper or RustFS is unreachable during creation, the
  project or catalog stays in a `failed` state with a **Retry** action until provisioning
  succeeds.
- A catalog can only be deleted once it is empty—drop its tables and namespaces first.
- Deleting a project removes its connections, ingestions, transformations, jobs, runs and
  endpoints. All catalogs of the project must be deleted first.

## Roles and access

Access is checked identically across the web console, the REST API and the MCP server. To
anyone who is not a member of a project, that project does not exist (`404 Not Found`),
except for individual query endpoints explicitly shared with them.

| Role | Scope | Permissions |
|---|---|---|
| **Platform admin** | Whole platform | Register and remove people, manage service accounts and tokens, create and delete projects, full owner access to every project |
| **Project owner** | One project | Add and remove project members, update project settings, create, update and delete catalogs, connections, ingestions, transformations, jobs and query endpoints, test and browse connections, share query endpoints with external consumers, plus everything a member can do |
| **Project member** | One project | Browse catalogs and table schemas, run SQL queries, view connections, ingestions, transformations, jobs and query endpoints, call the project's endpoints, start and cancel runs |
| **Consumer** | Specific endpoints | List and call only the query endpoints shared with them—cannot see the endpoint's SQL query or anything else in the project |

## Adding members

Project owners manage members on the project's **Members** page (both people and service
accounts):

- **People** are added by **email address**. Adding an unregistered email registers that
  person automatically; their account binds to their identity provider subject on their
  first login.
- **Service accounts** are added by **service account name** (for accounts created in
  Ternakdata) or by **IdP subject** (for OAuth2 client-credentials apps managed by your
  identity provider).

Every project keeps at least one owner: the last owner cannot be removed or demoted to
member.
