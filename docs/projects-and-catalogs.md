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
| Volume | Its files ([Volumes](./volumes.md#in-the-console)) | Copy path, Load into table, Rename, Delete |

The **+** above the tree creates a catalog. Everyone sees only the items for what they may do:
creating, changing and deleting catalogs, and **Load into table**, are for owners; the rest follows
[`write`](#grants).

## Roles and access

Access is checked identically across the web console, the REST API and the MCP server. To
anyone who is not a member of a project, that project does not exist (`404 Not Found`),
except for the endpoints of the collections given to them as a consumer.

| Role | Scope | Permissions |
|---|---|---|
| **Platform admin** | Whole platform | Register and remove people, create and delete projects, full owner access to every project |
| **Project owner** | One project | Add and remove project members, manage service accounts, their tokens and who may use them, update project settings, read and write every catalog, make [groups](#groups), give and take [grants](#grants), create, update and delete catalogs, connections, ingestions, transformations, jobs, query endpoints and collections, test and browse connections, give collections to consumers, plus everything a member can do |
| **Project member** | One project | Browse, and query with SQL, the catalogs, namespaces and tables [they may read](#grants), work with the volumes, files and namespaces that their grants reach, view connections, ingestions, transformations, jobs, collections and service accounts (not their tokens), view and call the project's query endpoints, start runs with default parameters, run jobs, cancel runs. With [use permission](./jobs-and-runs.md#use-permission) on a service account, also publish the transformations and jobs' scripts that run as it, start them and its other targets with any parameters and see its [runs' details](./jobs-and-runs.md#run-details) |
| **Consumer** | Specific collections | List the collections given to them and call their query endpoints—cannot see an endpoint's SQL query or anything else in the project |

## Grants

A **grant** gives a person, a service account or a [group](#groups) of the project access to a
catalog, a namespace, a table or a volume.

| Grant on | `read` | `write` does that, and |
|---|---|---|
| Catalog | Reads all it holds | Creates and drops namespaces, and does the below in each |
| Namespace | Reads all it holds | Creates, changes, renames and drops the tables, volumes and namespaces in it. A run can drop the namespace itself, but not create it or one beside it |
| Table | Reads it | Changes and drops it. To rename it, or create it again, takes `write` on its namespace |
| Volume | Lists and downloads its files | Uploads, changes and deletes its files. To rename or delete it takes `write` on its namespace |

- What a catalog or namespace holds includes what is made in it later.
- A view counts as a table. Reading one also takes `read` on the tables it reads.
- Queries only read. `write` is for runs, and for work on volumes and namespaces in the console
  and the API. All people cannot be given it.

Owners and platform admins read and write every catalog without a grant. Everyone else reaches only what
they are given; **a new service account reaches nothing**.

- Owners see, give, change and take grants on the page **Access**, or at
  `/api/v1/projects/{project}/grants`. No MCP tool changes them.
- Each has one grant on an object: giving another access changes it. Grants add up, one's own
  and those of one's groups: with `write` on a namespace and `read` on its catalog, both work.
- A new catalog comes with `read` for All people. To keep it closed, clear **All people may
  read it** in the form, or send `all_people_read: false`.
- A change works at once, also for people who are signed in and for running runs. Only a query
  that already reads its tables finishes, and an ingestion's
  [storage keys](./jobs-and-runs.md#storage-keys) last until they expire. While Lakekeeper is
  down, a change [waits](#while-lakekeeper-is-down), except on a volume: the control plane itself
  checks those.
- A grant goes when its catalog is deleted, when its namespace, or the one of its table, is
  deleted in the console or the API, when its volume or group is
  deleted, or when its person or service account leaves the project.
  A disabled service account keeps its grants, for when it is enabled again.

What someone has no grant on is closed to their queries and runs. A query that names such a
table says `not found, or you have no access`, as for a table that does not exist.

It is also hidden from them, in the console, the API and MCP:

- Lists leave it out, and asking for it by name is a `404`, as for a name that nothing has.
- A catalog or namespace shows when they may read something in it, and shows only that.
- The definitions of ingestions, transformations and query endpoints show to every member, with
  the names in them.

### Groups

A **group** gives its members the same access. Owners make groups on the page **Access**, tab
**Groups**, or at `/api/v1/projects/{project}/groups`.

- Its members are people and service accounts of the project, each in any number of groups. A
  group cannot be in a group.
- With `write`, the runs of its service accounts write. Its people work on volumes and
  namespaces; nobody's queries write.
- Joining and leaving work at once, as a grant does.
- Its name is unique in the project. Renaming it changes no access.
- Deleting it deletes its grants. The console first says how many.
- Who leaves the project leaves its groups.

**All people** is the built-in group of every person in the project, without its service
accounts. It follows the project's members by itself, and cannot be changed.

### While Lakekeeper is down

Grants, groups and members can still be changed. The change is saved, and tried again until Lakekeeper
has it, also after a restart.

| | |
|---|---|
| The API | Answers `202` instead of `200`, `201` or `204`. `GET /api/v1/projects/{project}/grants/waiting` lists what waits, and who loses access by it |
| The page **Access** | Counts the changes that wait, and marks a grant as **not applied yet** |
| Who loses access by it | Runs no query, and no run starts or goes on as them past its [run token](./jobs-and-runs.md#run-tokens). For a group, that is each of its members, and for All people every person in the project |
| Everyone else | Is not held back, nor is who only gets access |

Creating or deleting a project or a catalog does not wait: it fails, and can be repeated.

### Missing grants

An ingestion, transformation or query endpoint can be saved while its
[run-as account](./jobs-and-runs.md#run-as-account) lacks a grant it is known to need. Until the
account has it, its own or through a group:

- The forms of ingestions and transformations offer to give `write` on the destination as they
  save. It is given only if the offer is left on.
- The page warns the project's members and names the grant. Owners can give it there.
- The API lists it as `missing_grants`; so do the MCP tools `list_ingestions` and
  `list_endpoints`.

### Grants go by name

A grant names its object, so it can be given before the object exists. Names are kept in
lowercase: the catalog server compares them without case.

A grant on a volume is the exception: the volume must exist, and the grant stays with it when it is
renamed.

| Given on a name that nothing has | |
|---|---|
| `write` on a namespace | Creates the namespace. One it is in must exist |
| `read` on a namespace, or either on a table | Is kept, and shown as **waiting for object** |

A grant is for whatever has the name. When a run ends, in any way, the control plane checks the
catalogs its service account may write, and those of its target:

| The run | After it |
|---|---|
| Created what a grant waits for | The grant works |
| Dropped a table and created it again | Its grants work on the new one |
| Renamed a table | The table loses the grants on its old name, and gets those on its new one |

The check takes a moment, and minutes for thousands of new tables. The project's next run starts
after it, or after 30 seconds. Until its turn, a table that was created again is closed to its
readers, and a renamed one still open to those of its old name. A waiting grant also starts to
work when its namespace is created in the console or the API.

Creating a table, view or namespace gives no lasting access to it: after the check, the run's
service account reaches it by its grants only.

### Hide one namespace

Grants only add access; none takes away. To hide `lab.salaries` from someone who reads `lab`,
take away the grant on `lab` and give `read` on each other namespace. They then read no
namespace made later until it is given. Look at the grants of their groups too, and of All
people.

Keep sensitive data in a **catalog of its own**, made without **All people may read it**. No
grant on another catalog reaches it, and its files are in a bucket of their own.

## Adding members

Project owners add people on the project's **Members** page, by **email address**. Adding an
unregistered email registers that person automatically; their account binds to their identity
provider subject on their first login.

The project's [service accounts](./agents-and-mcp.md#service-accounts) are listed
there too. Each is a member from the moment it is created until it is deleted: its role cannot
be changed, nor can it be removed.

Every project keeps at least one owner: the last owner cannot be removed or demoted to
member.

## Leaving

Removing a member, or deleting a service account, takes away everything it had in the project
at once: its grants, its place in groups, and its access to what it created. A query or run that still goes on as it
fails at its next request. Its tables stay, for those who have a grant on them. Other
projects are not touched.

- Who is added again starts with what All people may read.
- Who is removed on **Users** leaves every project.
- A platform admin who loses that role keeps the projects they are a member of.
