# Workspaces

A **workspace** is a tree of code files in a project: SQL, Python, notebooks and dbt
projects written in the platform. The project stays the top container; a workspace holds
code, never data. A transformation, a [Python ingestion](./ingestion.md#python-ingestions) or a
[job's script](./jobs-and-runs.md#scripts) runs code of a shared workspace once it is
[published](./transformations.md#publishing-workspace-code).

| Workspace | Made by | Who sees it | Rename and delete |
|---|---|---|---|
| Built-in private | The system, one per member on joining the project | Only that member | Never |
| Built-in shared | The system, one per project | Every member reads and writes it | Never |
| Added private | Any member | Only that member | That member |
| Added shared | Any member | Every member reads and writes it | Who added it, or an owner |

| Rule | |
|---|---|
| Private | To anyone else, owners and platform admins included, it does not exist (`404`) |
| Names | Unique among the project's shared workspaces, or among a member's private ones, ignoring case |
| Number | A member adds at most `WORKSPACE_MAX_PER_MEMBER` to a project (20, [configurable](./configuration.md)); past it, `409` |
| Leaving the project | The member's private workspaces go, with their files. Shared ones they added stay, and only owners rename or delete them |
| Deleting | Takes every file in it. Refused with `409` while a transformation, an ingestion or a job takes its code from it. Versions published from it stay, and keep running |

## Files

A file's **type** follows its extension. Any other extension is refused.

| Extension | Editor | Saved as |
|---|---|---|
| `.sql` | code (SQL) | UTF-8 text, as written |
| `.py` | code (Python) | UTF-8 text, as written |
| `.ipynb` | notebook | A valid Jupyter notebook (nbformat 4), **without outputs**: those belong to runs. Empty content makes a notebook without cells |
| `.txt` | plain | UTF-8 text, as written, such as `requirements.txt` |
| `.yml` | code (YAML) | UTF-8 text, as written, such as a dbt project's `dbt_project.yml` |

`GET /api/v1/workspace-file-types` lists them, for clients to pick an editor.

| Rule | |
|---|---|
| Paths | Folders separated by `/`. No `..`, `.`, empty parts, `\`, control characters or leading `/`, also when percent-encoded; at most 1024 bytes |
| Folders | Exist while they hold a file; there are no empty folders on the backend. A file and a folder never share a path |
| Saving | Each save names the **revision** it edits. If someone saved since, it is refused with `409` and nothing is overwritten: read the file again, then save |
| Moving | A file or a whole folder moves or is renamed at once; nothing may be at the new path yet. A file given another extension must fit its new type |
| Sizes | At most `WORKSPACE_MAX_FILE_SIZE` a file (1 MiB) and `WORKSPACE_MAX_SIZE` a workspace (500 MiB), both [configurable](./configuration.md); past them, `413` |

Content is stored once however many files hold it, keyed by Git's blob hash (the `hash`
of a file, as `git hash-object` gives it).

## Packages

A `requirements.txt` in the folder of a transformation, a Python ingestion or a script names the
Python packages its runs get.
When the folder is [published](./transformations.md#publishing-workspace-code):

1. The control plane resolves it with `uv pip compile` into a **lockfile**: every package
   pinned, with the hashes of its wheels, for the runner image's Python (3.15 on Linux).
   If it cannot be resolved, the publish fails with `400` and the resolver's message.
2. An orchestrator installs the lockfile into an **environment**, in a build container
   ([Environments](./architecture.md#environments)).
3. Runs of the version get the environment read-only at `/environment`, without internet.

| Rule | |
|---|---|
| Lines | One requirement per line, as pip reads them: `pandas>=2`, `requests[socks]==2.32.3; python_version >= "3.12"`. Comments and `\` continuations are fine. Options (`-r`, `--index-url`), `${VARIABLES}`, URLs and paths are refused |
| Wheels only | A package with only a source distribution is refused: installing a wheel runs none of its code |
| Index | PyPI only |
| Shared | An environment is keyed by its lockfile's hash: versions with the same lockfile share it, installed once |
| Until installed | A run of the version is refused: `409` while its packages install, `400` if they could not be. Publishing again installs them again |
| Removed | When no version uses it any more |

**Versions** on its page shows each version's packages: click the status
for the lockfile and the build log.

## In the console

**Workspace** in a project's sidebar opens `/p/{project}/workspace` with the sidebar
collapsed: a collapsible, resizable panel on the left with every workspace the caller
sees, the shared ones first, beside one open file in the editor. The built-in private one is
named after the caller, as `max@example.com (Me)`. A file's address,
`/p/{project}/workspace/{workspace id}/{path}`, stays the same when its workspace is renamed.
Each folder is read when first opened; the editor follows the file type's editor: code
highlighted by its language, plain text, or a notebook's cells (code and markdown, edited
but not run).

| To | Do |
|---|---|
| Open a file | Click it, or Enter on it in the tree |
| Add a workspace | `+` › **New workspace**, then its name and who sees it |
| Rename or delete a workspace | `⋯` on it, if you may. **Delete** says how many files go, and asks for the name |
| Make a folder | `+` › **New folder** (or `⋯` on a root or folder), then its path. Lives only in the console until a file is saved in it |
| Make a file | `+` › **New file** (or `⋯` on a root or folder), then its path. Folders in the path come with it |
| Upload files | `+` › **Upload** (or `⋯` on a root or folder) to upload text files under `WORKSPACE_MAX_FILE_SIZE` |
| Rename or move | Row `⋯` › **Rename** (`F2`) or **Move**, or the open editor's `⋯`. A folder moves with every file in it |
| Delete | Row `⋯` › **Delete** (`Delete`), or the open editor's `⋯`, and confirm |
| Save | **Save** or Ctrl+S (⌘S). If someone saved since the file was opened, nothing is saved: **Reload** shows their version, after **Copy my version** keeps yours |

The toolbar shows the file's breadcrumb path, its save state (`Saved`, `Unsaved changes`,
`Saving…`), **Save** and `⋯`; the status bar shows the file type, who last saved it and
when, and the cursor's line and column. In a shared workspace, the toolbar also has:

| Button | On | Who |
|---|---|---|
| **Create job** | A Python file or notebook that no job, ingestion or transformation runs | Owners. Opens the [job's form](./jobs-and-runs.md#scripts) with the file filled in |
| **Run** | The main file of a job, a [transformation](./transformations.md#publishing-workspace-code) or a Python ingestion | Members. Runs the published version. For a job it says **as published** when the file has changed since |
| **Publish** | The same files | Those who may [publish](./jobs-and-runs.md#use-permission) it |

**Create job** and **Publish** save the file first, and stop when it cannot be saved. When
several run the file, a menu lists them by name.

The tree takes arrow keys: up and down move, right opens a folder, left closes it or goes
to its parent. Tab indents in the editor; Esc, then Tab, leaves it. Leaving a file or the
page with unsaved changes asks first, and a file with unsaved changes is not renamed or moved.

### Names from the catalog

**Files** and **Catalog** at the top of the panel switch between the file tree and the tables
you may read. `>>` on a table or a column, or Ctrl+Enter (⌘Enter) on its row, puts its name at
the editor's cursor, in place of selected text. A click moves the focus to the editor; the keys
leave it in the panel, for the next name. The [SQL editor](./sql-editor.md) has the same panel.

| Where the cursor is | A table | A column |
|---|---|---|
| SQL, or any text but Python | `lab.shop.orders` | `amount` |
| Python | `"lab.shop.orders"` | `"amount"` |
| Python, inside quotes | `lab.shop.orders` | `amount` |

- A name that is not a plain word gets backticks: ``lab.shop.`2026 orders` ``. A column in
  Python outside quotes does not, as in `df["unit price"]`.
- Names of one kind inserted one after another become a list: `order_id, status, amount`.
- The line below the catalog says where a name goes. A file not clicked yet takes it at its
  end; in a notebook, click in a cell first.

## API

Under `/api/v1/projects/{project}/workspaces`, with every parameter in the
[API reference](/api). A path in a workspace goes in the `path` query parameter or the body.

| Method and path | Does |
|---|---|
| `GET /` | The caller's private workspaces, then the project's shared ones |
| `POST /` | Add one: `{"display_name": "Reports", "private": false}` |
| `GET /{id}` | Get a workspace, with its `file_count` and whether the caller may rename and delete it (`can_manage`) |
| `PATCH /{id}` | Rename it: `{"display_name": "Monthly reports"}` |
| `DELETE /{id}` | Delete it, with its files |
| `GET /{id}/folders?path=q` | One level of a folder: its folders, then its files |
| `POST /{id}/folders/move` | Move or rename a folder: `{"path": "q", "to": "queries"}` |
| `DELETE /{id}/folders?path=q` | Delete every file under a folder |
| `POST /{id}/files` | Create a file: `{"path": "q/daily.sql", "content": "select 1"}` |
| `GET /{id}/files?path=q/daily.sql` | Read it: content, `revision`, `hash`, size, `updated_by`, `updated_at` |
| `PUT /{id}/files?path=q/daily.sql` | Save it: `{"content": "select 2", "revision": 1}` |
| `POST /{id}/files/move` | Move or rename a file: `{"path": "q/daily.sql", "to": "daily.sql"}` |
| `DELETE /{id}/files?path=q/daily.sql` | Delete it (`&revision=` to delete only that revision) |
