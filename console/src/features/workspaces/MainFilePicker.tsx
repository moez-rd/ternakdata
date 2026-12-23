import { useQueries } from '@tanstack/react-query'
import { useId, useState } from 'react'
import type { WorkspaceEntry } from '@/api/client'
import { Tree, type TreeItem, type TreeStatus } from '@/components/ui/Tree'
import { folderQuery } from '@/features/workspaces/api'
import { fileIcon, foldersOf } from '@/features/workspaces/workspacePaths'
import { cn } from '@/lib/cn'

/**
 * Picks the main file of code from a workspace: a tree of its folder there, offering the
 * files `accepts` takes. Each folder is read when it opens. `value` is relative to `folder`,
 * as the code's `main` is.
 */
export function MainFilePicker({
  label = 'Main file',
  project,
  workspace,
  accepts,
  hint,
  error,
  folder,
  value,
  onChange,
}: {
  label?: string
  project: string
  /** The workspace's id. */
  workspace: string
  /** Whether a file, by its path below the folder, can be the main file. */
  accepts: (path: string) => boolean
  /** Says what the main file is. */
  hint: string
  /** What is wrong with the choice, in place of the hint. */
  error?: string | null
  folder: string
  value: string
  onChange: (main: string) => void
}) {
  const root = folder ? `${folder.replace(/\/+$/, '')}/` : ''
  const [expanded, setExpanded] = useState(() => new Set(value ? foldersOf(root + value) : []))
  const messageId = useId()
  const open = [root, ...[...expanded].filter((id) => id.startsWith(root) && id !== root)]
  const listings = useQueries({
    queries: open.map((path) => ({
      ...folderQuery({ project, id: workspace }, path),
      retry: false,
    })),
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
      <span className="font-medium">{label}</span>
      <div
        data-error={error ? '' : undefined}
        className={cn(
          'max-h-72 overflow-y-auto rounded-md border p-1',
          error ? 'border-danger' : 'border-border',
        )}
      >
        <Tree
          label={label}
          aria-invalid={Boolean(error)}
          aria-describedby={messageId}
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
              {root ? `No file to run in ${root}` : 'No file to run in this workspace'}
            </span>
          }
        />
      </div>
      {error ? (
        <span id={messageId} className="text-sm text-danger">
          {error}
        </span>
      ) : (
        <span id={messageId} className="text-sm wrap-anywhere text-muted">
          {value ? (
            <>
              Runs <code>{root + value}</code>.{' '}
            </>
          ) : null}
          {hint}
        </span>
      )}
    </div>
  )
}
