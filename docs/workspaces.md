# Workspaces

A **workspace** is a tree of code files in a project: SQL, Python, notebooks and dbt
projects written in the platform. The project stays the top container; a workspace holds
code, never data. A transformation or a [Python ingestion](./ingestion.md#python-ingestions)
runs code of the shared workspace once an owner
[publishes](./transformations.md#publishing-workspace-code) it.

| Workspace | Who has it | Who sees it |
|---|---|---|
| Private | Every member of the project gets one on joining | Only that member; others, owners and platform admins included, get `404`. It goes, with its files, when the member leaves the project |
| Shared | Every project gets one when created; deleted with the project | Every member reads and writes its files |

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

A `requirements.txt` in the folder of a transformation or a Python ingestion names the Python
packages its runs get.
When an owner [publishes](./transformations.md#publishing-workspace-code) the folder:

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
collapsed: a collapsible, resizable file panel on the left with two roots — **Mine** (the
caller's private workspace) and **Shared** (the project's shared workspace) — beside one
open file in the editor (`/p/{project}/workspace/mine/…` or `/p/{project}/workspace/shared/…`).
Each folder is read when first opened; the editor follows the file type's editor: code
highlighted by its language, plain text, or a notebook's cells (code and markdown, edited
but not run).

| To | Do |
|---|---|
| Open a file | Click it, or Enter on it in the tree |
| Make a folder | `+` › **New folder** (or `⋯` on a root or folder), then its path. Lives only in the console until a file is saved in it |
| Make a file | `+` › **New file** (or `⋯` on a root or folder), then its path. Folders in the path come with it |
| Upload files | `+` › **Upload** (or `⋯` on a root or folder) to upload text files under `WORKSPACE_MAX_FILE_SIZE` |
| Rename or move | Row `⋯` › **Rename** (`F2`) or **Move**, or the open editor's `⋯`. A folder moves with every file in it |
| Delete | Row `⋯` › **Delete** (`Delete`), or the open editor's `⋯`, and confirm |
| Save | **Save** or Ctrl+S (⌘S). If someone saved since the file was opened, nothing is saved: **Reload** shows their version, after **Copy my version** keeps yours |

The toolbar shows the file's breadcrumb path, its save state (`Saved`, `Unsaved changes`,
`Saving…`), **Save** and `⋯`; the status bar shows the file type, who last saved it and
when, and the cursor's line and column. A shared file that is the main file of a
[transformation](./transformations.md#publishing-workspace-code) also gets **Run**, which
runs its published version, and for owners **Publish**.

The tree takes arrow keys: up and down move, right opens a folder, left closes it or goes
to its parent. Tab indents in the editor; Esc, then Tab, leaves it. Leaving a file or the
page with unsaved changes asks first, and a file with unsaved changes is not renamed or moved.

## API

Under `/api/v1/projects/{project}/workspaces`, with every parameter in the
[API reference](/api). A path in a workspace goes in the `path` query parameter or the body.

| Method and path | Does |
|---|---|
| `GET /` | The caller's private workspace, if any, then the project's shared one |
| `GET /{id}` | Get a workspace |
| `GET /{id}/folders?path=q` | One level of a folder: its folders, then its files |
| `POST /{id}/folders/move` | Move or rename a folder: `{"path": "q", "to": "queries"}` |
| `DELETE /{id}/folders?path=q` | Delete every file under a folder |
| `POST /{id}/files` | Create a file: `{"path": "q/daily.sql", "content": "select 1"}` |
| `GET /{id}/files?path=q/daily.sql` | Read it: content, `revision`, `hash`, size, `updated_by`, `updated_at` |
| `PUT /{id}/files?path=q/daily.sql` | Save it: `{"content": "select 2", "revision": 1}` |
| `POST /{id}/files/move` | Move or rename a file: `{"path": "q/daily.sql", "to": "daily.sql"}` |
| `DELETE /{id}/files?path=q/daily.sql` | Delete it (`&revision=` to delete only that revision) |
