# Glossary

The words Ternakdata uses, one meaning each. Use them in code, docs, the console and
commit messages. Where the code lives is in [docs/architecture.md](docs/architecture.md).

## Organizing

| Term | Meaning |
| --- | --- |
| Project | The top container. Has its own members, catalogs, connections, ingestions, transformations, jobs, query endpoints and collections |
| Catalog | A set of Iceberg namespaces in a project, kept in its own storage bucket |
| Namespace | A group of tables and volumes in a catalog |
| Table | An Iceberg table in a namespace |
| Workspace | A tree of code files in a project, private to a member or shared with the project. The system makes one of each (built-in); members add more |
| SQL editor | The project page that runs SQL on its catalogs, in a query session |
| File type | What a workspace file is, from its extension: its editor, its language and how it is checked on save |
| Volume | A folder of files in a namespace, beside its tables. Reached by a grant on it, its namespace or its catalog. Files have a logical path, `volume://<catalog>/<namespace>/<volume>/<path>` |
| Platform admin | Creates projects and registers users |
| Owner | A project member who manages the project and its resources |
| Member | A person or service account that works in a project |
| Principal | The person or service account an action runs as |
| Service account | A non-human identity of one project, with its own tokens, for apps and jobs. Always a member, never an owner |
| Run-as account | The service account a target or a query endpoint runs as, whoever starts it |
| Use permission | Lets a member publish to, run with any parameters, and see the run details of what runs as a service account. Owners have it for every service account of the project |
| Grant | Access to a catalog, namespace, table or volume, and all it holds, given to a person, a service account or a group: `read`, or `write`, which reads too. Only owners give and take grants; they need none themselves |
| Group | A named set of a project's members, made by an owner, that grants are given to; never a group in a group. Says which data they reach, where a role (owner, member) says what they may do |
| All people | The built-in group of every person in a project, without its service accounts. Gets `read` on each new catalog unless an owner decides otherwise |
| Connected app | An AI agent a person let act as them on the MCP server, until they disconnect it |
| MCP client | An AI agent's app as the MCP server knows it: by its client metadata document, or registered by a platform admin |

## Building

Which work goes in an ingestion, a transformation or a job: [Where work belongs](docs/overview.md#where-work-belongs).

| Term | Meaning |
| --- | --- |
| Connection | How to reach an external system: settings and one write-only secret. Belongs to a project and is shared by everything that needs it |
| Kind | The variant of a connection, transformation or protocol, served by one module in a registry |
| Connector | The module that serves one kind of connection: its settings, how to check and look inside it, how to read it |
| Capability | What a connector can do beyond checking its connection: list objects, sample, read incrementally, merge |
| Custom connection | A connection of kind `custom`: values and a secret that only a Python ingestion's code reads |
| Ingestion | Copies data from a connection into a catalog namespace, loads files of a volume into tables, or loads what its own Python code gives |
| Python ingestion | An ingestion whose source is a dlt source defined in a published workspace file, given its connection's settings and secret |
| Transformation | Builds tables from tables, with a dbt project from a code source |
| Code source | Where the code of a transformation or a script lives: Git, or a folder of a shared workspace of the project |
| Script | The Python file or notebook of a job, for work that is neither an ingestion nor a transformation, from a code source: made with the job, with its id and name. In the console, "Python file" or "Notebook" |
| Main file | The file a target runs: a dbt project's `dbt_project.yml`, a `.py` file, or a notebook's `.ipynb` |
| Run parameters | What one run is asked to do, by its target: an ingestion's tables, a dbt command, or the typed parameters of a script |
| Version | A target's workspace code as it was published (a transformation's, a Python ingestion's or a script's): what its runs run, never the live files |
| Ternakdata version | Which build of Ternakdata an image is: `sha-<commit>` when published, `local…` when built locally ([Configuration](docs/configuration.md#ternakdata-version)) |
| Lockfile | What a version's `requirements.txt` resolved to at publish: every package pinned, with its hashes |
| Environment | The packages of one lockfile, installed once and mounted read-only into the runs of every version with that lockfile |
| Target | What a job or run runs: an ingestion, a transformation or a script |
| Job | Runs a target on a schedule or after another target succeeds, with retries. The target is one of the project's, or a script of the job's own |
| Run | One execution of a target |
| Run details | What can hold data of a run: its parameters, error, result, log and output. Only people with use permission on the account it ran as see them |
| Run output | What a run keeps besides its log and result: a notebook's executed notebook |
| Runner | The program that does one kind of run, with only its spec: the dlt runner (ingestions), the dbt runner (transformations), and the Python runner (scripts) |
| Run container | The container a run runs in, made from the runner image for that run alone and removed when it ends |
| Build container | The container an environment is installed in: internet, no secret, nothing of the platform |
| Launcher | How the orchestrator starts and removes run and build containers: `docker` now |
| Issuer | The control plane as an OIDC issuer: signs the tokens of every machine identity, and Lakekeeper trusts only it. The IdP proves who people are |
| Run token | A run's short-lived token, its run-as account's: that account's grants decide what it reads and writes. Renewed while the run runs |
| Query token | A query session's token, to read only, as the principal the query runs as: that principal's grants decide what it reads. Lasts one query |
| Storage keys | An ingestion run's temporary object storage keys, limited to its namespace, for dlt's own files |
| Volume signer | The control plane signing the S3 requests of runs and Spark sessions for the files of the volumes their grants reach, checked at every request, so neither holds a storage key for them |
| Volume file system | Spark's `volume://` paths: a Hadoop `FileSystem` whose every S3 request the volume signer signs |

## Backup

| Term | Meaning |
| --- | --- |
| Backup | An encrypted copy of the whole platform at one moment, kept outside the server |
| Backup destination | Where backups are kept: S3 storage or a folder |
| Backup history | The backups and checks that were asked for, run or ended, and how. In PostgreSQL |
| Recovery password | The password that opens every backup. Without it none can be restored |
| Restore | Building the whole platform again from one backup, on an empty server |
| Installation | One Ternakdata with its data. Its backups carry its id, and it removes no others. A restored one has a new id |

## Sharing

| Term | Meaning |
| --- | --- |
| Data sharing | The feature for giving data to consumers |
| Query endpoint | A fixed `SELECT` query of a project with typed parameters; called over HTTP or with the MCP tool `call_endpoint`. In any number of collections |
| Collection | A named set of a project's query endpoints (tables later), the consumers who may call them, and the protocols it enables |
| Consumer | A person or service account that a collection is given to, without being a project member |
| Protocol | How consumers read a collection: HTTP now, Postgres and Iceberg REST later |
