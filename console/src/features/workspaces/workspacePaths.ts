// Paths in a workspace are relative; a folder's ends with "/" and "" is the top.
// Tree item IDs prefix that path with the root ("mine/" or "shared/").

export type WorkspaceScope = 'mine' | 'shared'

export interface ScopedItem {
  scope: WorkspaceScope
  path: string
  folder: boolean
}

const MAX_PATH_BYTES = 1024

export const scopeLabel = (scope: WorkspaceScope) => (scope === 'mine' ? 'Mine' : 'Shared')

export const treeId = (scope: WorkspaceScope, path = '') => `${scope}/${path}`

export function parseTreeId(id: string): ScopedItem | null {
  for (const scope of ['mine', 'shared'] as const) {
    const prefix = `${scope}/`
    if (id.startsWith(prefix)) {
      const path = id.slice(prefix.length)
      return { scope, path, folder: path === '' || path.endsWith('/') }
    }
  }
  return null
}

export function parseOpenFile(value: unknown): string | undefined {
  if (typeof value !== 'string') {
    return undefined
  }
  const item = parseTreeId(value)
  return item && !item.folder && item.path.length > 0 ? value : undefined
}

/** The folder an entry is in: "" for the top. */
export function parentOf(path: string): string {
  const trimmed = path.endsWith('/') ? path.slice(0, -1) : path
  return trimmed.slice(0, trimmed.lastIndexOf('/') + 1)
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
  const forms = [folder]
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
  for (const form of forms) {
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
