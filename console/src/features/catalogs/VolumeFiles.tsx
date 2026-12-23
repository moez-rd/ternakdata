import { useInfiniteQuery, type UseMutationResult } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useState } from 'react'
import type { VolumeEntry } from '@/api/client'
import {
  canPreview,
  fileUrl,
  folderQuery,
  useDeleteFile,
  useDeleteFolder,
  type VolumeRef,
} from '@/features/catalogs/api'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import {
  AlertDialog,
  AlertDialogActions,
  AlertDialogClose,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/AlertDialog'
import { Button } from '@/components/ui/Button'
import { formatBytes, formatDateTime } from '@/lib/format'
import { copyPath } from '@/features/catalogs/copyPath'
import { buttonStyles } from '@/lib/styles'
import { toast } from '@/lib/toast'
import { EmptyState } from '@/components/ui/EmptyState'

const VOLUME_ROUTE = '/p/$project/catalog/$catalog/namespaces/$namespace/volumes/$volume'

/** The way from the volume down to `folder`, each step a link. */
export function Breadcrumbs({
  volume,
  root,
  folder,
}: {
  volume: VolumeRef
  root: string
  folder: string
}) {
  const names = folder.split('/').filter(Boolean)
  const params = {
    project: volume.project,
    catalog: volume.catalog,
    namespace: volume.namespace,
    volume: volume.volume,
  }
  return (
    <nav aria-label="Folder" className="mb-3 flex flex-wrap items-center gap-1 text-sm">
      <Link to={VOLUME_ROUTE} params={params} search={{}}>
        {root}
      </Link>
      {names.map((name, index) => {
        const path = names.slice(0, index + 1).join('/') + '/'
        return (
          <span key={path} className="flex items-center gap-1">
            {index > 0 && <span className="text-muted">/</span>}
            {index === names.length - 1 ? (
              <span>{name}</span>
            ) : (
              <Link to={VOLUME_ROUTE} params={params} search={{ path }}>
                {name}
              </Link>
            )}
          </span>
        )
      })}
    </nav>
  )
}

/** One level of a folder: its folders, then its files, in pages. Deletes only with `mayWrite`. */
export function FolderTable({
  volume,
  root,
  folder,
  mayWrite,
}: {
  volume: VolumeRef
  root: string
  folder: string
  mayWrite: boolean
}) {
  const listing = useInfiniteQuery(folderQuery(volume, folder))
  const deleteFile = useDeleteFile(volume)
  const deleteFolder = useDeleteFolder(volume)

  if (listing.isPending) {
    return <p className="text-muted">Reading the folder…</p>
  }
  if (listing.isError) {
    return <ErrorMessage error={listing.error} />
  }
  const entries = listing.data.pages.flatMap((page) => page.entries)
  if (entries.length === 0) {
    return (
      <EmptyState title={folder ? 'This folder is empty' : 'No files'}>
        {!folder && mayWrite && 'Upload some, or write them from a tool.'}
      </EmptyState>
    )
  }
  return (
    <>
      <table>
        <thead>
          <tr>
            <th>Name</th>
            <th>Size</th>
            <th>Modified</th>
            <th>
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {entries.map((entry) => (
            <EntryRow
              key={entry.path}
              volume={volume}
              relative={entry.path.slice(root.length)}
              entry={entry}
              mayWrite={mayWrite}
              deleteFile={deleteFile}
              deleteFolder={deleteFolder}
            />
          ))}
        </tbody>
      </table>
      {listing.hasNextPage && (
        <Button
          type="button"
          variant="quiet"
          disabled={listing.isFetchingNextPage}
          onClick={() => void listing.fetchNextPage()}
        >
          {listing.isFetchingNextPage ? 'Reading…' : 'Show more'}
        </Button>
      )}
    </>
  )
}

function EntryRow({
  volume,
  relative,
  entry,
  mayWrite,
  deleteFile,
  deleteFolder,
}: {
  volume: VolumeRef
  relative: string
  entry: VolumeEntry
  mayWrite: boolean
  deleteFile: UseMutationResult<unknown, Error, string>
  deleteFolder: UseMutationResult<unknown, Error, string>
}) {
  const params = {
    project: volume.project,
    catalog: volume.catalog,
    namespace: volume.namespace,
    volume: volume.volume,
  }
  return (
    <tr>
      <td>
        {entry.folder ? (
          <Link
            to={VOLUME_ROUTE}
            params={params}
            search={{ path: relative }}
            className="inline-flex items-center gap-1.5"
          >
            <Icon name="folder" className="text-muted" />
            {entry.name}
          </Link>
        ) : (
          <span className="inline-flex items-center gap-1.5">
            <Icon name="file" className="text-muted" />
            {entry.name}
          </span>
        )}
      </td>
      <td className="whitespace-nowrap">{entry.size == null ? '' : formatBytes(entry.size)}</td>
      <td className="whitespace-nowrap">{entry.modified_at ? formatDateTime(entry.modified_at) : ''}</td>
      <td>
        <div className="flex flex-wrap justify-end gap-2">
          {!entry.folder && canPreview(relative) && (
            <a
              href={fileUrl(volume, relative)}
              target="_blank"
              rel="noopener noreferrer"
              className={buttonStyles('quiet', undefined, { size: 'sm' })}
            >
              <Icon name="preview" />
              Preview
            </a>
          )}
          {!entry.folder && (
            <a href={fileUrl(volume, relative)} download className={buttonStyles('quiet', undefined, { size: 'sm' })}>
              <Icon name="download" />
              Download
            </a>
          )}
          <Button type="button" variant="quiet" size="sm" onClick={() => copyPath(entry.path)}>
            <Icon name="copy" />
            Copy path
          </Button>
          {mayWrite && (
            <ConfirmDelete
              what={entry.folder ? 'folder' : 'file'}
              path={entry.path}
              remove={entry.folder ? deleteFolder : deleteFile}
              argument={relative}
            />
          )}
        </div>
      </td>
    </tr>
  )
}

function ConfirmDelete({
  what,
  path,
  remove,
  argument,
}: {
  what: 'file' | 'folder'
  path: string
  remove: UseMutationResult<unknown, Error, string>
  argument: string
}) {
  const [open, setOpen] = useState(false)

  function onOpenChange(next: boolean) {
    setOpen(next)
    if (!next) {
      remove.reset()
    }
  }

  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogTrigger render={<Button type="button" variant="quiet" size="sm" />}>
        <Icon name="delete" />
        Delete
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>Delete {what}</AlertDialogTitle>
        <AlertDialogDescription>
          {what === 'folder'
            ? 'This deletes every file in the folder and its subfolders.'
            : 'This deletes the file.'}{' '}
          It cannot be undone.
        </AlertDialogDescription>
        <p className="break-all">
          <code>{path}</code>
        </p>
        <ErrorMessage error={remove.error} />
        <AlertDialogActions>
          <AlertDialogClose render={<Button type="button" variant="quiet" />}>
            Cancel
          </AlertDialogClose>
          <Button
            type="button"
            variant="danger"
            disabled={remove.isPending}
            onClick={() =>
              remove.mutate(argument, {
                onSuccess: () => {
                  setOpen(false)
                  toast.add({ title: `Deleted ${what} ${path}.` })
                },
              })
            }
          >
            <Icon name="delete" />
            {remove.isPending ? 'Deleting…' : `Delete ${what}`}
          </Button>
        </AlertDialogActions>
      </AlertDialogContent>
    </AlertDialog>
  )
}
