import { useQueries, useSuspenseQuery } from '@tanstack/react-query'
import { useState } from 'react'
import type { WorkspaceEntry } from '@/api/client'
import { Tree, type TreeItem, type TreeStatus } from '@/components/ui/Tree'
import { acceptsMain, mainHint } from '@/features/transformations/kinds'
import { folderQuery, workspacesQuery } from '@/features/workspaces/api'
import { fileIcon } from '@/features/workspaces/workspacePaths'

/**
 * Picks a workspace transformation's main file: a tree of its folder in the project's shared
 * workspace, offering the files its kind can run. Each folder is read when it opens.
 * `value` is relative to `folder`, as the code's `main` is.
 */
export function MainFilePicker({
  project,
  kind,
  folder,
  value,
  onChange,
}: {
  project: string
  kind: string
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
      ?.filter((entry) => entry.folder || acceptsMain(kind, entry.path.slice(root.length)))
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
      <span>Main file</span>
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
      <small className="text-muted">
        {value ? (
          <>
            Runs <code>{root + value}</code>.{' '}
          </>
        ) : null}
        {mainHint(kind)}
      </small>
    </div>
  )
}
