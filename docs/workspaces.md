# Workspaces

A **workspace** is a tree of code files in a project: SQL, Python and notebooks written
in the platform. The project stays the top container; a workspace holds code, never data.

| Workspace | Who has it | Who sees it |
|---|---|---|
| Private | Every member of the project gets one on joining | Only that member; others, owners and platform admins included, get `404`. It goes, with its files, when the member leaves the project |
| Shared | Owners create, rename and delete it | Every member reads and writes its files |

## Files

A file's **type** follows its extension. Any other extension is refused.

| Extension | Editor | Saved as |
|---|---|---|
| `.sql` | code (SQL) | UTF-8 text, as written |
| `.py` | code (Python) | UTF-8 text, as written |
| `.ipynb` | notebook | A valid Jupyter notebook (nbformat 4), **without outputs**: those belong to runs. Empty content makes a notebook without cells |
| `.txt` | plain | UTF-8 text, as written, such as `requirements.txt` |

`GET /api/v1/workspace-file-types` lists them, for clients to pick an editor.

| Rule | |
|---|---|
| Paths | Folders separated by `/`. No `..`, `.`, empty parts, `\`, control characters or leading `/`, also when percent-encoded; at most 1024 bytes |
| Folders | Exist while they hold a file; there are no empty folders. A file and a folder never share a path |
| Saving | Each save names the **revision** it edits. If someone saved since, it is refused with `409` and nothing is overwritten: read the file again, then save |
| Moving | A file or a whole folder moves or is renamed at once; nothing may be at the new path yet. A file given another extension must fit its new type |
| Sizes | At most `WORKSPACE_MAX_FILE_SIZE` a file (1 MiB) and `WORKSPACE_MAX_SIZE` a workspace (100 MiB), both [configurable](./configuration.md); past them, `413` |

Content is stored once however many files hold it, keyed by Git's blob hash (the `hash`
of a file, as `git hash-object` gives it).

## In the console

**Workspaces** in a project's sidebar lists the caller's private workspace and the shared
ones; owners add one with **New workspace**, and rename or delete it at the bottom of its
page. The private one is at `/p/{project}/workspaces/~`.

A workspace's page has its files as a tree beside the open file. Each folder is read when
first opened. The editor follows the file type's editor: code highlighted by its language,
plain text, or a notebook's cells (code and markdown, edited but not run).

| To | Do |
|---|---|
| Open a file | Click it, or Enter on it in the tree |
| Make a file | **New file**, then its path. Folders in the path come with it |
| Rename or move | Select it, then the pencil or F2. A folder moves with every file in it |
| Delete | Select it, then the bin or Delete, and confirm |
| Save | **Save** or Ctrl+S (⌘S). If someone saved since the file was opened, nothing is saved: **Reload** shows their version, after **Copy my version** keeps yours |

The tree takes arrow keys: up and down move, right opens a folder, left closes it or goes
to its parent. Tab indents in the editor; Esc, then Tab, leaves it. Leaving a file or the
page with unsaved changes asks first, and a file with unsaved changes is not moved.

## API

Under `/api/v1/projects/{project}/workspaces`, with every parameter in the
[API reference](/api). A path in a workspace goes in the `path` query parameter or the body.

| Method and path | Does |
|---|---|
| `GET /` | The caller's private workspace, then the shared ones |
| `POST /` | Create a shared workspace: `{"name": "analytics"}` |
| `GET`, `PATCH`, `DELETE /{id}` | Get, rename (`{"name": …}`) or delete a shared one (`?confirm_name=` its name) |
| `GET /{id}/folders?path=q` | One level of a folder: its folders, then its files |
| `POST /{id}/folders/move` | Move or rename a folder: `{"path": "q", "to": "queries"}` |
| `DELETE /{id}/folders?path=q` | Delete every file under a folder |
| `POST /{id}/files` | Create a file: `{"path": "q/daily.sql", "content": "select 1"}` |
| `GET /{id}/files?path=q/daily.sql` | Read it: content, `revision`, `hash`, size |
| `PUT /{id}/files?path=q/daily.sql` | Save it: `{"content": "select 2", "revision": 1}` |
| `POST /{id}/files/move` | Move or rename a file: `{"path": "q/daily.sql", "to": "daily.sql"}` |
| `DELETE /{id}/files?path=q/daily.sql` | Delete it (`&revision=` to delete only that revision) |
