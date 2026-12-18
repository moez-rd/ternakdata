import { useQueries, useSuspenseQuery } from '@tanstack/react-query'
import { useRef, useState, type ComponentProps, type FormEvent } from 'react'
import {
  fileTypesQuery,
  folderQuery,
  useCreateFile,
  useDelete,
  useMove,
  type WorkspaceRef,
} from '@/features/workspaces/api'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import {
  AlertDialog,
  AlertDialogActions,
  AlertDialogClose,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogTitle,
} from '@/components/ui/AlertDialog'
import { Button } from '@/components/ui/Button'
import { Field, FieldDescription, FieldInput, FieldLabel } from '@/components/ui/Field'
import { FilterInput } from '@/components/ui/FilterInput'
import { MenuItem } from '@/components/ui/Menu'
import { Tree, type TreeItem, type TreeStatus } from '@/components/ui/Tree'
import { Banner } from '@/components/ui/Banner'
import { foldersOf, parentOf } from '@/features/workspaces/workspacePaths'
import { toast } from '@/lib/toast'

// An entry of the tree. A folder's path ends with "/"; folders exist while they hold a file.
export type Item = { path: string; folder: boolean }

type Dialog = { kind: 'new' } | { kind: 'move' | 'delete'; item: Item }

/** Where focus goes when a dialog closes: the tree's active row. */
type FinalFocus = ComponentProps<typeof AlertDialogContent>['finalFocus']

const asItem = (item: TreeItem): Item => ({ path: item.id, folder: item.id.endsWith('/') })

/**
 * A workspace's files as a tree (`ui/Tree`), each folder read when it is first opened. The
 * open file is selected. Each row's ⋯ menu renames, moves or deletes it; F2 and Delete do too.
 */
export function WorkspaceTree({
  workspace,
  openFile,
  unsavedFile,
  onOpen,
  onMoved,
  onDeleted,
}: {
  workspace: WorkspaceRef
  openFile: string | undefined
  /** The open file, while it has changes not saved: it is not moved then. */
  unsavedFile: string | undefined
  onOpen: (path: string) => void
  onMoved: (from: Item, to: string) => void
  onDeleted: (item: Item) => void
}) {
  const tree = useRef<HTMLUListElement>(null)
  const [expanded, setExpanded] = useState(() => new Set(openFile ? foldersOf(openFile) : []))
  // Folders opened so far stay read, so the filter finds what is in them after they close.
  const [read, setRead] = useState(() => new Set(['', ...expanded]))
  // The last entry clicked or acted on: a new file goes into its folder.
  const [current, setCurrent] = useState<Item | null>(openFile ? { path: openFile, folder: false } : null)
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const [filter, setFilter] = useState('')

  const folders = [...read]
  const listings = useQueries({ queries: folders.map((folder) => folderQuery(workspace, folder)) })
  const listingOf = new Map(folders.map((folder, index) => [folder, listings[index]]))

  const finalFocus: FinalFocus = () =>
    tree.current?.querySelector<HTMLElement>('[role="treeitem"][tabindex="0"]') ?? true

  function open(next: Set<string>) {
    setExpanded(next)
    setRead((before) => new Set([...before, ...next]))
  }

  function reveal(path: string) {
    open(new Set([...expanded, ...foldersOf(path)]))
  }

  function act(kind: 'move' | 'delete', item: Item) {
    setCurrent(item)
    setDialog({ kind, item })
  }

  function folderStatus(folder: string): { status?: TreeStatus; children?: TreeItem[] } {
    const listing = listingOf.get(folder)
    if (!listing) {
      return {}
    }
    if (listing.isError) {
      return { status: { error: listing.error, retry: () => void listing.refetch() } }
    }
    if (listing.isPending) {
      return { status: 'loading' }
    }
    return { children: listing.data.entries.map(entryItem) }
  }

  function entryItem(entry: { path: string; name: string; folder: boolean }): TreeItem {
    const item = { path: entry.path, folder: entry.folder }
    return {
      id: entry.path,
      label: entry.name.replace(/\/$/, ''),
      icon: entry.folder ? 'folder' : 'file',
      openIcon: entry.folder ? 'folder-open' : undefined,
      branch: entry.folder,
      ...(entry.folder ? folderStatus(entry.path) : {}),
      actions: (
        <>
          <MenuItem onClick={() => act('move', item)}>
            <Icon name="rename" />
            Rename or move
          </MenuItem>
          <MenuItem className="text-danger" onClick={() => act('delete', item)}>
            <Icon name="delete" />
            Delete
          </MenuItem>
        </>
      ),
    }
  }

  const top = folderStatus('')

  return (
    <div className="flex min-h-0 flex-col gap-2">
      <div className="flex gap-2">
        <FilterInput label="Filter files" value={filter} onChange={setFilter} className="min-w-0 flex-1" />
        <Button type="button" variant="quiet" onClick={() => setDialog({ kind: 'new' })}>
          <Icon name="file-new" />
          New file
        </Button>
      </div>
      <Tree
        ref={tree}
        label="Files"
        items={top.children ?? []}
        status={top.status}
        expanded={expanded}
        onExpandedChange={open}
        selected={openFile}
        filter={filter}
        onActivate={(entry) => {
          const item = asItem(entry)
          setCurrent(item)
          if (!item.folder) {
            onOpen(item.path)
          }
        }}
        onItemKeyDown={(event, entry) => {
          if (event.key === 'F2' || event.key === 'Delete') {
            event.preventDefault()
            act(event.key === 'F2' ? 'move' : 'delete', asItem(entry))
          }
        }}
        empty={<p className="m-0 px-2 text-sm text-muted">No files yet. A new file makes the folders in its path.</p>}
        className="min-h-0 flex-1 overflow-auto"
      />
      {dialog?.kind === 'new' && (
        <NewFileDialog
          workspace={workspace}
          finalFocus={finalFocus}
          folder={current ? (current.folder ? current.path : parentOf(current.path)) : ''}
          onClose={() => setDialog(null)}
          onCreated={(path) => {
            reveal(path)
            setCurrent({ path, folder: false })
            onOpen(path)
          }}
        />
      )}
      {dialog?.kind === 'move' && (
        <MoveDialog
          workspace={workspace}
          finalFocus={finalFocus}
          item={dialog.item}
          unsavedFile={unsavedFile}
          onClose={() => setDialog(null)}
          onMoved={(to) => {
            const path = dialog.item.folder ? `${to}/` : to
            // A folder that was open stays open where it went.
            open(new Set([...expanded, ...foldersOf(path), ...(expanded.has(dialog.item.path) ? [path] : [])]))
            setCurrent({ path, folder: dialog.item.folder })
            onMoved(dialog.item, path)
          }}
        />
      )}
      {dialog?.kind === 'delete' && (
        <DeleteDialog
          workspace={workspace}
          finalFocus={finalFocus}
          item={dialog.item}
          onClose={() => setDialog(null)}
          onDeleted={() => {
            setCurrent(null)
            onDeleted(dialog.item)
          }}
        />
      )}
    </div>
  )
}

function NewFileDialog({
  workspace,
  finalFocus,
  folder,
  onClose,
  onCreated,
}: {
  workspace: WorkspaceRef
  /** Where the focus goes when it closes: the tree. */
  finalFocus: FinalFocus
  folder: string
  onClose: () => void
  onCreated: (path: string) => void
}) {
  const { data: types } = useSuspenseQuery(fileTypesQuery())
  const create = useCreateFile(workspace)
  const [path, setPath] = useState(folder)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    create.mutate({ path }, {
      onSuccess: (file) => {
        onClose()
        onCreated(file.path)
      },
    })
  }

  return (
    <AlertDialog open onOpenChange={(open) => !open && onClose()}>
      <AlertDialogContent finalFocus={finalFocus}>
        <AlertDialogTitle>New file</AlertDialogTitle>
        <form onSubmit={onSubmit}>
          <Field>
            <FieldLabel>Path</FieldLabel>
            <FieldInput
              required
              autoFocus
              autoComplete="off"
              spellCheck={false}
              value={path}
              onChange={(event) => setPath(event.target.value)}
            />
            <FieldDescription>
              Its extension sets its type: {types.map((type) => type.extension).join(', ')}. A
              path such as <code>reports/daily.sql</code> makes its folders too.
            </FieldDescription>
          </Field>
          <ErrorMessage error={create.error} />
          <AlertDialogActions>
            <AlertDialogClose render={<Button type="button" variant="quiet" />}>
              Cancel
            </AlertDialogClose>
            <Button type="submit" disabled={create.isPending}>
              {create.isPending ? 'Creating…' : 'Create file'}
            </Button>
          </AlertDialogActions>
        </form>
      </AlertDialogContent>
    </AlertDialog>
  )
}

function MoveDialog({
  workspace,
  finalFocus,
  item,
  unsavedFile,
  onClose,
  onMoved,
}: {
  workspace: WorkspaceRef
  /** Where the focus goes when it closes: the tree. */
  finalFocus: FinalFocus
  item: Item
  unsavedFile: string | undefined
  onClose: () => void
  onMoved: (to: string) => void
}) {
  const move = useMove(workspace)
  const from = item.path.replace(/\/$/, '')
  const [to, setTo] = useState(from)
  const what = item.folder ? 'folder' : 'file'
  const holdsUnsaved =
    unsavedFile !== undefined &&
    (item.folder ? unsavedFile.startsWith(item.path) : unsavedFile === item.path)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    move.mutate(
      { path: from, to, folder: item.folder },
      {
        onSuccess: () => {
          onClose()
          toast.add({ title: `Moved ${from} to ${to}.` })
          onMoved(to)
        },
      },
    )
  }

  return (
    <AlertDialog open onOpenChange={(open) => !open && onClose()}>
      <AlertDialogContent finalFocus={finalFocus}>
        <AlertDialogTitle>Rename or move {what}</AlertDialogTitle>
        <form onSubmit={onSubmit}>
          <Field>
            <FieldLabel>New path</FieldLabel>
            <FieldInput
              required
              autoFocus
              autoComplete="off"
              spellCheck={false}
              value={to}
              onChange={(event) => setTo(event.target.value)}
            />
            <FieldDescription>
              {item.folder
                ? 'Every file in it moves along, all at once.'
                : 'A new extension changes its type, if its content suits the new one.'}
            </FieldDescription>
          </Field>
          {holdsUnsaved && (
            <Banner tone="warn">
              Save <code>{unsavedFile}</code> first: it has changes not saved yet.
            </Banner>
          )}
          <ErrorMessage error={move.error} />
          <AlertDialogActions>
            <AlertDialogClose render={<Button type="button" variant="quiet" />}>
              Cancel
            </AlertDialogClose>
            <Button type="submit" disabled={move.isPending || to === from || holdsUnsaved}>
              {move.isPending ? 'Moving…' : `Move ${what}`}
            </Button>
          </AlertDialogActions>
        </form>
      </AlertDialogContent>
    </AlertDialog>
  )
}

function DeleteDialog({
  workspace,
  finalFocus,
  item,
  onClose,
  onDeleted,
}: {
  workspace: WorkspaceRef
  /** Where the focus goes when it closes: the tree. */
  finalFocus: FinalFocus
  item: Item
  onClose: () => void
  onDeleted: () => void
}) {
  const remove = useDelete(workspace)
  const what = item.folder ? 'folder' : 'file'

  function onDelete() {
    remove.mutate(
      { path: item.path, folder: item.folder },
      {
        onSuccess: () => {
          onClose()
          toast.add({ title: `Deleted ${what} ${item.path}.` })
          onDeleted()
        },
      },
    )
  }

  return (
    <AlertDialog open onOpenChange={(open) => !open && onClose()}>
      <AlertDialogContent finalFocus={finalFocus}>
        <AlertDialogTitle>Delete {what}</AlertDialogTitle>
        <AlertDialogDescription>
          {item.folder ? (
            <>
              This deletes <code>{item.path}</code> and every file in it.
            </>
          ) : (
            <>
              This deletes <code>{item.path}</code>.
            </>
          )}{' '}
          It cannot be undone.
        </AlertDialogDescription>
        <ErrorMessage error={remove.error} />
        <AlertDialogActions>
          <AlertDialogClose render={<Button type="button" variant="quiet" />}>
            Cancel
          </AlertDialogClose>
          <Button type="button" variant="danger" disabled={remove.isPending} onClick={onDelete}>
            <Icon name="delete" />
            {remove.isPending ? 'Deleting…' : `Delete ${what}`}
          </Button>
        </AlertDialogActions>
      </AlertDialogContent>
    </AlertDialog>
  )
}
