import { useQueries, useSuspenseQuery } from '@tanstack/react-query'
import { useState } from 'react'
import type { WorkspaceEntry } from '@/api/client'
import { Tree, type TreeItem, type TreeStatus } from '@/components/ui/Tree'
import { folderQuery, workspacesQuery } from '@/features/workspaces/api'
import { fileIcon } from '@/features/workspaces/workspacePaths'

/**
 * Picks the main file of code from a workspace: a tree of its folder in the project's shared
 * workspace, offering the files `accepts` takes. Each folder is read when it opens. `value`
 * is relative to `folder`, as the code's `main` is.
 */
export function MainFilePicker({
  project,
  accepts,
  hint,
  folder,
  value,
  onChange,
}: {
  project: string
  /** Whether a file, by its path below the folder, can be the main file. */
  accepts: (path: string) => boolean
  /** Says what the main file is. */
  hint: string
  folder: string
  value: string
  onChange: (main: string) => void
}) {
  const { data: workspaces } = useSuspenseQuery(workspacesQuery(project))
  const shared = workspaces.find((workspace) => !workspace.private)
  const root = folder ? `${folder.replace(/\/+$/, '')}/` : ''
  const [expanded, setExpanded] = useState<Set<string>>(new Set())
  const open = [root, ...[...expanded].filter((id) => id.startsWith(root) && id !== root)]
  const listings = useQueries({
    queries: shared
      ? open.map((path) => ({ ...folderQuery({ project, id: shared.id }, path), retry: false }))
      : [],
  })
  const listingOf = new Map(open.map((path, index) => [path, listings[index]]))

  function items(path: string): TreeItem[] | undefined {
    const entries = listingOf.get(path)?.data?.entries
    return entries
      ?.filter((entry) => entry.folder || accepts(entry.path.slice(root.length)))
      .map(item)
  }

  function item(entry: WorkspaceEntry): TreeItem {
    if (!entry.folder) {
      return { id: entry.path, label: entry.name, icon: fileIcon(entry.file_type) }
    }
    const listing = listingOf.get(entry.path)
    const status: TreeStatus | undefined = listing?.isPending
      ? 'loading'
      : listing?.error
        ? { error: listing.error, retry: () => void listing.refetch() }
        : undefined
    return {
      id: entry.path,
      label: entry.name.replace(/\/$/, ''),
      icon: 'folder',
      openIcon: 'folder-open',
      branch: true,
      children: items(entry.path),
      status,
      emptyLabel: 'No file to run here',
    }
  }

  const top = listingOf.get(root)
  return (
    <div className="flex flex-col gap-1">
      <span className="font-medium">Main file</span>
      <div className="max-h-72 overflow-y-auto rounded-md border border-border p-1">
        <Tree
          label="Main file"
          items={items(root) ?? []}
          expanded={expanded}
          onExpandedChange={setExpanded}
          selected={value ? root + value : undefined}
          onActivate={(picked) => {
            if (!picked.branch && picked.children === undefined) {
              onChange(picked.id.slice(root.length))
            }
          }}
          status={
            top?.isPending
              ? 'loading'
              : top?.error
                ? { error: top.error, retry: () => void top.refetch() }
                : undefined
          }
          empty={
            <span className="text-muted">
              {root ? `No file to run in ${root}` : 'No file to run in the shared workspace'}
            </span>
          }
        />
      </div>
      <span className="text-sm text-muted">
        {value ? (
          <>
            Runs <code>{root + value}</code>.{' '}
          </>
        ) : null}
        {hint}
      </span>
    </div>
  )
}
