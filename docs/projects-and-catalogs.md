# Projects & Catalogs

Every resource in Ternakdata—catalogs, connections, ingestions, transformations, jobs,
queries and query endpoints—belongs to a **project**.

## Data hierarchy

![Project, catalog, namespace, table](./images/hierarchy.svg)

| Level | What it is | How it is addressed |
|---|---|---|
| **Project** | The top container, with its own members, catalogs, [workspaces](./workspaces.md), ingestions and jobs. Maps 1:1 to a Lakekeeper project | By id (`b11c2f189d25`) |
| **Catalog** | An Iceberg warehouse in Lakekeeper with its own S3 bucket in RustFS (`ternakdata-<id>`) | First part of a SQL table name (`lab`) |
| **Namespace** | An Iceberg namespace inside a catalog (what Spark SQL and dbt call a schema). Can be nested | Middle part of a SQL table name (`shop_raw`, or `bronze.crm`) |
| **Table / View** | An Apache Iceberg table (format v2, Parquet) or SQL view | `catalog.namespace.table` (`lab.shop_raw.orders`) |
| **Volume** | A folder of files in a namespace, beside its tables ([Volumes](./volumes.md)) | `volume://lab/shop_raw/landing/orders.csv` |

### Names and ids

- URLs, the REST API and the MCP tools address a project, connection, ingestion,
  transformation, job, query endpoint or collection by its **id**: 12 characters that never
  change.
- Its **display name** can change. It is unique among its kind in the project, whatever the
  case; a project's among all projects.
- A catalog is addressed by its **name in SQL** (`lab`, `sales_eu`): lowercase letters, digits
  and underscores, unique in the project and fixed at creation. It also has a display name and
  an optional description.

### Provisioning and deletion

- Creating a project or catalog sets up its counterpart in Lakekeeper (and its RustFS
  bucket for a catalog). If Lakekeeper or RustFS is unreachable during creation, the
  project or catalog stays in a `failed` state with a **Retry** action until provisioning
  succeeds.
- A catalog can only be deleted once it is empty—drop its tables and namespaces first.
- A namespace can only be deleted once it is empty: no tables, namespaces or volumes.
- Deleting a project removes its connections, ingestions, transformations, jobs, runs, query
  endpoints and collections. All catalogs of the project must be deleted first.

## Project overview

The project's home page (**Overview**) has shortcuts to the SQL editor, the workspace and the
runs. A banner appears above them when the project is not active or no orchestrator is running.

**Needs attention** lists:

- a catalog whose provisioning failed;
- an ingestion or transformation whose last run failed, among the project's latest 100 runs;
- workspace code that is not published, changed since its latest version, or whose packages
  failed to install.

## Catalog explorer

The console's **Catalog** page is one tree of the project's catalogs, their namespaces, and
the tables and volumes in them; the selected object shows beside it, and its path is in the
URL.

| Selected | Shows | In its ⋯ menu |
|---|---|---|
| Catalog | **Overview** (status, counts, created) and **Settings** (display name, description) | Create namespace, Delete |
| Namespace | What it holds | Create volume (one-level namespaces), Delete |
| Table | **Columns**, **Sample data** (its first 100 rows, read with Spark), **Details**; the ingestion that loads it | Query, Copy name |
| Volume | Its files ([Volumes](./volumes.md#in-the-console)) | Copy path, Delete |

The **+** above the tree creates a catalog. Creating, changing and deleting are for owners:
members do not see those items.

## Roles and access

Access is checked identically across the web console, the REST API and the MCP server. To
anyone who is not a member of a project, that project does not exist (`404 Not Found`),
except for the endpoints of the collections given to them as a consumer.

| Role | Scope | Permissions |
|---|---|---|
| **Platform admin** | Whole platform | Register and remove people, create and delete projects, full owner access to every project |
| **Project owner** | One project | Add and remove project members, manage service accounts, their tokens and who may use them, update project settings, read every catalog, give and take [grants](#grants), create, update and delete catalogs, namespaces, volumes, connections, ingestions, transformations, jobs, query endpoints and collections, test and browse connections, give collections to consumers, plus everything a member can do |
| **Project member** | One project | Browse catalogs and table schemas, list, read and delete the files of volumes, run SQL queries on the catalogs [they may read](#grants), view connections, ingestions, transformations, jobs, collections and service accounts (not their tokens), view and call the project's query endpoints, start runs with default parameters, run jobs, cancel runs. With [use permission](./jobs-and-runs.md#use-permission) on a service account, also publish the transformations that run as it, start its targets with any parameters and see its [runs' details](./jobs-and-runs.md#run-details) |
| **Consumer** | Specific collections | List the collections given to them and call their query endpoints—cannot see an endpoint's SQL query or anything else in the project |

## Grants

A **grant** gives a person or a service account of the project, or **All people**, access to a
catalog and all it holds. All people is the built-in group of every person in the project,
without its service accounts: it follows the project's members by itself, and cannot be
changed.

| Access | A person | A service account | All people |
|---|---|---|---|
| `read` | Queries read it | Its queries and runs, and the query endpoints that run as it, read it | Every person's queries read it |
| `write` | The same: queries only read | The same, and its runs create, change, drop and rename tables, and create and drop namespaces | Not possible |

Owners and platform admins read every catalog without a grant. Everyone else reaches only what
they are given; **a new service account reaches nothing**.

- Owners see, give, change and take grants on the page **Access**, or at
  `/api/v1/projects/{project}/grants`. No MCP tool changes them.
- Each has one grant on a catalog: giving another access changes it.
- A new catalog comes with `read` for All people. To keep it closed, clear **All people may
  read it** in the form, or send `all_people_read: false`.
- A change works at once, also for people who are signed in and for running runs. Only a query
  that already reads its tables finishes, and an ingestion's
  [storage keys](./jobs-and-runs.md#storage-keys) last until they expire. While Lakekeeper is
  unreachable or refuses it, the request fails and nothing changes.
- A grant goes when its catalog is deleted, or its person or service account leaves the
  project. A disabled service account keeps its grants, for when it is enabled again.

Without a grant, a catalog is closed to queries and runs: its tables, their sample data, and
its volumes' files read [from Spark](./volumes.md#from-spark). Members still see what it holds
(names, columns), and open its volumes' files in the console and the API.

## Adding members

Project owners add people on the project's **Members** page, by **email address**. Adding an
unregistered email registers that person automatically; their account binds to their identity
provider subject on their first login.

The project's [service accounts](./agents-and-mcp.md#service-accounts) are listed
there too. Each is a member from the moment it is created until it is deleted: its role cannot
be changed, nor can it be removed.

Every project keeps at least one owner: the last owner cannot be removed or demoted to
member.
