// Paths in a workspace are relative; a folder's ends with "/" and "" is the top.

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
