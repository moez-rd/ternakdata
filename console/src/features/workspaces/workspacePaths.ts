import type { FileType, Me, Workspace } from '@/api/client'
import type { IconName } from '@/components/Icon'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'

// Paths in a workspace are relative; a folder's ends with "/" and "" is the top.
// Tree item IDs prefix that path with the workspace's id, as a file's address does.

export interface WorkspaceItem {
  /** The workspace's id. */
  workspace: string
  path: string
  folder: boolean
}

const MAX_PATH_BYTES = 1024

const FILE_TYPE_LABELS: Record<string, string> = {
  '.sql': 'SQL',
  '.py': 'Python',
  '.ipynb': 'Notebook',
  '.txt': 'Plain text',
  '.yml': 'YAML',
}

const NEW_FILE_LABELS: Record<string, string> = {
  '.sql': 'SQL file',
  '.py': 'Python file',
  '.ipynb': 'Notebook',
  '.txt': 'Text file',
  '.yml': 'YAML file',
}

export const FILE_ICONS: Record<string, IconName> = {
  '.sql': 'file-sql',
  '.py': 'file-py',
  '.txt': 'file-txt',
  '.ipynb': 'notebook',
  '.yml': 'file-yml',
  '.yaml': 'file-yml',
}

export const fileIcon = (extension: string | null | undefined): IconName =>
  (extension && FILE_ICONS[extension]) || 'file'

export const newFileLabel = (fileType: FileType): string =>
  NEW_FILE_LABELS[fileType.extension] ?? `${fileTypeLabel(fileType)} file`

/** Valid nbformat 4.5 JSON with one empty code cell so new notebooks start ready to edit. */
export function emptyNotebookContent(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(4))
  const id = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
  return (
    JSON.stringify(
      {
        cells: [
          {
            cell_type: 'code',
            id,
            metadata: {},
            source: '',
            outputs: [],
            execution_count: null,
          },
        ],
        metadata: {},
        nbformat: 4,
        nbformat_minor: 5,
      },
      null,
      1,
    ) + '\n'
  )
}

type NamedUser = Pick<Me, 'email' | 'username'>

export const mineLabel = (me?: NamedUser) => {
  const identity = me?.email ?? me?.username
  return identity ? `${identity} (Me)` : 'Mine'
}

/** A workspace's name as shown: the built-in private one carries the user's. */
export const workspaceLabel = (
  workspace: Pick<Workspace, 'display_name' | 'private' | 'builtin'>,
  me?: NamedUser,
) => (workspace.private && workspace.builtin ? mineLabel(me) : workspace.display_name)

/** The id of the project's built-in shared workspace, where new code starts. */
export const sharedWorkspaceId = (
  workspaces: readonly Pick<Workspace, 'id' | 'private' | 'builtin'>[],
) => workspaces.find((workspace) => !workspace.private && workspace.builtin)?.id ?? ''

export const treeId = (workspace: string, path = '') => `${workspace}/${path}`

export function parseTreeId(id: string): WorkspaceItem | null {
  const slash = id.indexOf('/')
  if (slash <= 0) {
    return null
  }
  const path = id.slice(slash + 1)
  return { workspace: id.slice(0, slash), path, folder: path === '' || path.endsWith('/') }
}

/** The router location for opening a workspace file in `/p/$project/workspace/...`. */
export function workspaceFileLink(project: string, workspace: string, path: string) {
  return {
    to: '/p/$project/workspace/$',
    params: { project, _splat: treeId(workspace, path) },
  } as const
}

/** Breadcrumb segments for an open file: its workspace's label, each folder, then the filename. */
export function workspaceBreadcrumb(
  project: string,
  workspace: string,
  path: string,
): BreadcrumbItem[] {
  const parts = path.split('/').filter(Boolean)
  return [
    { label: workspace, to: '/p/$project/workspace', params: { project } },
    ...parts.map((label, index): BreadcrumbItem => {
      if (index === parts.length - 1) {
        return { label }
      }
      return { label, to: '/p/$project/workspace', params: { project } }
    }),
  ]
}

export function fileTypeLabel(fileType: FileType): string {
  return FILE_TYPE_LABELS[fileType.extension] ?? fileType.language ?? fileType.extension
}

/** The folder an entry is in: "" for the top. */
export function parentOf(path: string): string {
  const trimmed = path.endsWith('/') ? path.slice(0, -1) : path
  return trimmed.slice(0, trimmed.lastIndexOf('/') + 1)
}

/** The final segment of a file or folder path, without any trailing slash. */
export function baseName(path: string): string {
  const trimmed = path.endsWith('/') ? path.slice(0, -1) : path
  const slash = trimmed.lastIndexOf('/')
  return slash >= 0 ? trimmed.slice(slash + 1) : trimmed
}

/** The folders a path is in, outermost first. */
export function foldersOf(path: string): string[] {
  const folders: string[] = []
  for (let folder = parentOf(path); folder; folder = parentOf(folder)) {
    folders.unshift(folder)
  }
  return folders
}

function hasControlChars(text: string): boolean {
  for (let index = 0; index < text.length; index++) {
    const code = text.charCodeAt(index)
    if (code <= 0x1f || (code >= 0x7f && code <= 0x9f)) {
      return true
    }
  }
  return false
}

function decodedForms(path: string): string[] {
  const forms = [path]
  while (true) {
    const current = forms[forms.length - 1]
    try {
      const decoded = decodeURIComponent(current)
      if (decoded === current) {
        break
      }
      forms.push(decoded)
    } catch {
      break
    }
  }
  return forms
}

/** Checks a relative folder path as control_plane/paths.py checks paths. */
export function checkFolderInput(raw: string): { folder: string } | { error: string } {
  const stripped = raw.trim()
  if (stripped === '' || stripped === '/') {
    return { error: 'Enter a folder path.' }
  }
  const folder = stripped.endsWith('/') ? stripped.slice(0, -1) : stripped
  if (new TextEncoder().encode(folder).length > MAX_PATH_BYTES) {
    return { error: `A path holds at most ${MAX_PATH_BYTES} bytes.` }
  }
  for (const form of decodedForms(folder)) {
    if (form.startsWith('/')) {
      return { error: "A path is relative to its workspace: no leading '/'." }
    }
    if (form.includes('\\')) {
      return { error: "A path separates folders with '/', not '\\'." }
    }
    if (hasControlChars(form)) {
      return { error: 'A path cannot hold control characters.' }
    }
    for (const segment of form.split('/')) {
      if (segment === '' || segment === '.' || segment === '..') {
        return { error: `'${raw}' has an empty, '.' or '..' part; none is allowed.` }
      }
    }
  }
  return { folder: `${folder}/` }
}

/** Checks an optional destination folder path (empty means the workspace top). */
export function checkOptionalFolderInput(raw: string): { folder: string } | { error: string } {
  const trimmed = raw.trim()
  if (trimmed === '' || trimmed === '/') {
    return { folder: '' }
  }
  return checkFolderInput(trimmed)
}

/** Checks a single file or folder name for Rename (no slashes). */
export function checkNameInput(raw: string): { name: string } | { error: string } {
  const name = raw.trim()
  if (!name) {
    return { error: 'Enter a name.' }
  }
  for (const form of decodedForms(name)) {
    if (form.includes('/') || form.includes('\\')) {
      return { error: "Use Move to change folders; a name cannot hold '/' or '\\'." }
    }
    if (hasControlChars(form)) {
      return { error: 'A name cannot hold control characters.' }
    }
    if (form === '.' || form === '..') {
      return { error: `'${raw}' is not allowed.` }
    }
  }
  return { name }
}
