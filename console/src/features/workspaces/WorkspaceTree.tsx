import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useId, useRef, useState, type FormEvent, type KeyboardEvent, type RefObject } from 'react'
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
import { Banner } from '@/components/ui/Banner'
import { cn } from '@/lib/cn'
import { foldersOf, parentOf } from '@/features/workspaces/workspacePaths'
import { toast } from '@/lib/toast'

// An entry of the tree. A folder's path ends with "/"; folders exist while they hold a file.
export type Item = { path: string; folder: boolean }

const nameOf = (item: Item) => item.path.slice(parentOf(item.path).length).replace(/\/$/, '')

type Dialog = { kind: 'new' } | { kind: 'move' | 'delete'; item: Item }

/**
 * A workspace's files as a tree, each folder read when it is first opened. Keyboard: arrows
 * move and open folders, Enter opens, F2 renames or moves, Delete deletes.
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
  const treeId = useId()
  const tree = useRef<HTMLUListElement>(null)
  const [expanded, setExpanded] = useState(() => new Set(openFile ? foldersOf(openFile) : []))
  const [current, setCurrent] = useState<Item | null>(
    openFile ? { path: openFile, folder: false } : null,
  )
  const [dialog, setDialog] = useState<Dialog | null>(null)

  const itemId = (path: string) => `${treeId}-${encodeURIComponent(path)}`

  function reveal(path: string) {
    setExpanded((before) => new Set([...before, ...foldersOf(path)]))
  }

  function toggle(path: string, open = !expanded.has(path)) {
    setExpanded((before) => {
      const next = new Set(before)
      if (open) {
        next.add(path)
      } else {
        next.delete(path)
      }
      return next
    })
  }

  function activate(item: Item) {
    setCurrent(item)
    if (item.folder) {
      toggle(item.path)
    } else {
      onOpen(item.path)
    }
  }

  function focusItem(element: Element | undefined) {
    if (element instanceof HTMLElement) {
      setCurrent({ path: element.dataset.path ?? '', folder: element.dataset.folder === 'true' })
      element.scrollIntoView({ block: 'nearest' })
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLUListElement>) {
    const items = [...(tree.current?.querySelectorAll('[role="treeitem"]') ?? [])]
    const index = items.findIndex((element) => element.id === (current && itemId(current.path)))
    const here = index >= 0 ? current : null
    const handled = () => event.preventDefault()

    switch (event.key) {
      case 'ArrowDown':
        handled()
        focusItem(items[index + 1] ?? items[index])
        break
      case 'ArrowUp':
        handled()
        focusItem(items[Math.max(index - 1, 0)])
        break
      case 'Home':
        handled()
        focusItem(items[0])
        break
      case 'End':
        handled()
        focusItem(items.at(-1))
        break
      case 'ArrowRight':
        handled()
        if (here?.folder && !expanded.has(here.path)) {
          toggle(here.path, true)
        } else if (here?.folder) {
          const next = items[index + 1]
          if (next instanceof HTMLElement && next.dataset.path?.startsWith(here.path)) {
            focusItem(next)
          }
        }
        break
      case 'ArrowLeft':
        handled()
        if (here?.folder && expanded.has(here.path)) {
          toggle(here.path, false)
        } else if (here && parentOf(here.path)) {
          focusItem(document.getElementById(itemId(parentOf(here.path))) ?? undefined)
        }
        break
      case 'Enter':
        if (here) {
          handled()
          activate(here)
        }
        break
      case 'F2':
        if (here) {
          handled()
          setDialog({ kind: 'move', item: here })
        }
        break
      case 'Delete':
        if (here) {
          handled()
          setDialog({ kind: 'delete', item: here })
        }
        break
      default:
        if (index < 0 && items.length > 0 && event.key !== 'Tab') {
          focusItem(items[0])
        }
    }
  }

  const label = current ? nameOf(current) : undefined

  return (
    <div className="flex min-h-0 flex-col">
      <div className="mb-2 flex gap-1">
        <Button type="button" variant="quiet" onClick={() => setDialog({ kind: 'new' })}>
          <Icon name="file-new" />
          New file
        </Button>
        <Button
          type="button"
          variant="quiet"
          disabled={!current}
          aria-label={label ? `Rename or move ${label}` : 'Rename or move'}
          title="Rename or move (F2)"
          onClick={() => current && setDialog({ kind: 'move', item: current })}
        >
          <Icon name="rename" />
        </Button>
        <Button
          type="button"
          variant="quiet"
          disabled={!current}
          aria-label={label ? `Delete ${label}` : 'Delete'}
          title="Delete (Delete)"
          onClick={() => current && setDialog({ kind: 'delete', item: current })}
        >
          <Icon name="delete" />
        </Button>
      </div>
      <ul
        ref={tree}
        role="tree"
        aria-label="Files"
        tabIndex={0}
        aria-activedescendant={current ? itemId(current.path) : undefined}
        onKeyDown={onKeyDown}
        className="group m-0 min-h-0 flex-1 list-none overflow-auto rounded-md border border-border bg-surface p-1 text-sm focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
      >
        <FolderLevel
          workspace={workspace}
          folder=""
          level={1}
          expanded={expanded}
          current={current?.path}
          openFile={openFile}
          itemId={itemId}
          onActivate={(item) => {
            activate(item)
            tree.current?.focus()
          }}
        />
      </ul>
      {dialog?.kind === 'new' && (
        <NewFileDialog
          workspace={workspace}
          finalFocus={tree}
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
          finalFocus={tree}
          item={dialog.item}
          unsavedFile={unsavedFile}
          onClose={() => setDialog(null)}
          onMoved={(to) => {
            const path = dialog.item.folder ? `${to}/` : to
            reveal(path)
            // A folder that was open stays open where it went.
            if (expanded.has(dialog.item.path)) {
              toggle(path, true)
            }
            setCurrent({ path, folder: dialog.item.folder })
            onMoved(dialog.item, path)
          }}
        />
      )}
      {dialog?.kind === 'delete' && (
        <DeleteDialog
          workspace={workspace}
          finalFocus={tree}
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

function FolderLevel({
  workspace,
  folder,
  level,
  expanded,
  current,
  openFile,
  itemId,
  onActivate,
}: {
  workspace: WorkspaceRef
  folder: string
  level: number
  expanded: Set<string>
  current: string | undefined
  openFile: string | undefined
  itemId: (path: string) => string
  onActivate: (item: Item) => void
}) {
  const listing = useQuery(folderQuery(workspace, folder))
  const indent = { paddingLeft: `${level * 0.9}rem` }

  if (listing.isPending) {
    return (
      <li role="none" className="py-1 text-muted" style={indent}>
        Reading…
      </li>
    )
  }
  if (listing.isError) {
    return (
      <li role="none" style={indent}>
        <ErrorMessage error={listing.error} />
      </li>
    )
  }
  if (listing.data.entries.length === 0) {
    return (
      <li role="none" className="px-2 py-1 text-muted">
        No files yet. A new file makes the folders in its path.
      </li>
    )
  }
  return listing.data.entries.map((entry) => {
    const open = entry.folder && expanded.has(entry.path)
    const active = entry.path === current
    const opened = entry.path === openFile
    return (
      <li
        key={entry.path}
        id={itemId(entry.path)}
        role="treeitem"
        aria-level={level}
        aria-expanded={entry.folder ? open : undefined}
        aria-selected={entry.folder ? undefined : opened}
        data-path={entry.path}
        data-folder={entry.folder}
      >
        <div
          // The tree has the focus; a click picks the entry, not a focusable element.
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => onActivate({ path: entry.path, folder: entry.folder })}
          style={{ paddingLeft: `${(level - 1) * 0.9 + 0.25}rem` }}
          className={cn(
            'flex cursor-pointer items-center gap-1.5 rounded py-1 pr-2 hover:bg-bg',
            active && 'bg-bg group-focus-visible:outline-2 group-focus-visible:-outline-offset-2 group-focus-visible:outline-accent',
            opened && 'font-semibold text-accent',
          )}
        >
          {entry.folder ? (
            <Icon name={open ? 'chevron-down' : 'chevron-right'} className="text-muted" />
          ) : (
            <span className="w-4 shrink-0" />
          )}
          <Icon
            name={entry.folder ? (open ? 'folder-open' : 'folder') : 'file'}
            className={opened ? 'text-accent' : 'text-muted'}
          />
          <span className="truncate">{entry.name.replace(/\/$/, '')}</span>
        </div>
        {open && (
          <ul role="group" className="m-0 list-none p-0">
            <FolderLevel
              workspace={workspace}
              folder={entry.path}
              level={level + 1}
              expanded={expanded}
              current={current}
              openFile={openFile}
              itemId={itemId}
              onActivate={onActivate}
            />
          </ul>
        )}
      </li>
    )
  })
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
  finalFocus: RefObject<HTMLElement | null>
  folder: string
  onClose: () => void
  onCreated: (path: string) => void
}) {
  const { data: types } = useSuspenseQuery(fileTypesQuery())
  const create = useCreateFile(workspace)
  const [path, setPath] = useState(folder)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    create.mutate(path, {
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
              className="font-mono"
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
  finalFocus: RefObject<HTMLElement | null>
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
              className="font-mono"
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
  finalFocus: RefObject<HTMLElement | null>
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
