import { useQueries, useSuspenseQuery } from '@tanstack/react-query'
import { useRef, useState, type ComponentProps, type FormEvent } from 'react'
import type { Workspace } from '@/api/client'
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
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Field, FieldDescription, FieldInput, FieldLabel } from '@/components/ui/Field'
import { FilterInput } from '@/components/ui/FilterInput'
import { MenuItem } from '@/components/ui/Menu'
import { Select } from '@/components/ui/Select'
import { Tree, type TreeItem, type TreeStatus } from '@/components/ui/Tree'
import {
  fileTypesQuery,
  folderQuery,
  useCreateFile,
  useDelete,
  useMove,
  type WorkspaceRef,
} from '@/features/workspaces/api'
import {
  checkFolderInput,
  foldersOf,
  parentOf,
  parseTreeId,
  scopeLabel,
  treeId,
  type ScopedItem,
  type WorkspaceScope,
} from '@/features/workspaces/workspacePaths'
import { toast } from '@/lib/toast'

type Dialog =
  | { kind: 'new-file' | 'new-folder'; scope: WorkspaceScope; folder: string }
  | { kind: 'move' | 'delete'; item: ScopedItem; draftOnly: boolean }

/** Where focus goes when a dialog closes: the tree's active row. */
type FinalFocus = ComponentProps<typeof AlertDialogContent>['finalFocus']

const ROOTS: readonly WorkspaceScope[] = ['mine', 'shared']

/**
 * The project's workspaces in one tree (`ui/Tree`), with two roots (`Mine` and `Shared`).
 * Each folder is read when first opened. Empty folders created with **New folder** stay in
 * the console until a file is saved in them.
 */
export function WorkspaceTree({
  project,
  mine,
  shared,
  openFile,
  unsavedFile,
  onOpen,
  onMoved,
  onDeleted,
}: {
  project: string
  mine: Workspace | undefined
  shared: Workspace
  openFile: string | undefined
  /** The open file, while it has changes not saved yet: it is not moved then. */
  unsavedFile: string | undefined
  onOpen: (fileId: string) => void
  onMoved: (from: ScopedItem, toPath: string) => void
  onDeleted: (item: ScopedItem) => void
}) {
  const tree = useRef<HTMLUListElement>(null)
  const workspaceOf = (scope: WorkspaceScope): Workspace | undefined =>
    scope === 'mine' ? mine : shared

  const initialExpanded = () => {
    const ids = new Set<string>(['shared/'])
    if (mine) {
      ids.add('mine/')
    }
    if (openFile) {
      for (const ancestor of foldersOf(openFile)) {
        ids.add(ancestor)
      }
    }
    return ids
  }

  const initialRead = () => {
    const ids = new Set<string>(['shared/'])
    if (mine) {
      ids.add('mine/')
    }
    if (openFile) {
      for (const ancestor of foldersOf(openFile)) {
        const parsed = parseTreeId(ancestor)
        if (parsed && workspaceOf(parsed.scope)) {
          ids.add(ancestor)
        }
      }
    }
    return ids
  }

  const [expanded, setExpanded] = useState(initialExpanded)
  // Server-backed folders opened so far stay read, so the filter finds what is in them after they close.
  const [read, setRead] = useState(initialRead)
  // Console-only empty folders, keyed by full tree id ("mine/a/", "shared/reports/").
  const [draftFolders, setDraftFolders] = useState<Set<string>>(() => new Set())
  // The last entry clicked or acted on: a new file or folder goes into its folder.
  const [current, setCurrent] = useState<ScopedItem | null>(() =>
    openFile ? parseTreeId(openFile) : null,
  )
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const [filter, setFilter] = useState('')

  const readIds = [...read].filter((id) => {
    const parsed = parseTreeId(id)
    return parsed !== null && workspaceOf(parsed.scope) !== undefined
  })
  const listings = useQueries({
    queries: readIds.map((id) => {
      const parsed = parseTreeId(id)!
      return folderQuery({ project, id: workspaceOf(parsed.scope)!.id }, parsed.path)
    }),
  })
  const listingOf = new Map(readIds.map((id, index) => [id, listings[index]]))

  const finalFocus: FinalFocus = () =>
    tree.current?.querySelector<HTMLElement>('[role="treeitem"][tabindex="0"]') ?? true

  function isServerFolder(scope: WorkspaceScope, folderPath: string): boolean {
    if (folderPath === '') {
      return true
    }
    const parentId = treeId(scope, parentOf(folderPath))
    const parentListing = listingOf.get(parentId)
    return (
      parentListing?.data?.entries.some(
        (entry) => entry.folder && entry.path === folderPath,
      ) ?? false
    )
  }

  const isDraftOnly = (scope: WorkspaceScope, folderPath: string) =>
    folderPath !== '' &&
    draftFolders.has(treeId(scope, folderPath)) &&
    !isServerFolder(scope, folderPath)

  function openFolders(next: Set<string>) {
    setExpanded(next)
    setRead((before) => {
      const added = [...next].filter((id) => {
        const parsed = parseTreeId(id)
        return (
          parsed !== null &&
          workspaceOf(parsed.scope) !== undefined &&
          !isDraftOnly(parsed.scope, parsed.path)
        )
      })
      return new Set([...before, ...added])
    })
  }

  function reveal(id: string) {
    openFolders(new Set([...expanded, ...foldersOf(id)]))
  }

  function defaultTarget(): { scope: WorkspaceScope; folder: string } {
    if (current && workspaceOf(current.scope)) {
      return {
        scope: current.scope,
        folder: current.folder ? current.path : parentOf(current.path),
      }
    }
    return { scope: mine ? 'mine' : 'shared', folder: '' }
  }

  function act(kind: 'move' | 'delete', item: ScopedItem) {
    if (item.path === '') {
      return
    }
    setCurrent(item)
    setDialog({
      kind,
      item,
      draftOnly: item.folder && isDraftOnly(item.scope, item.path),
    })
  }

  function draftChildrenOf(scope: WorkspaceScope, folderPath: string, serverFolderPaths: Set<string>): TreeItem[] {
    const parentId = treeId(scope, folderPath)
    const names: { id: string; path: string; name: string }[] = []
    for (const draftId of draftFolders) {
      const parsed = parseTreeId(draftId)
      if (!parsed || parsed.scope !== scope || parsed.path === '' || serverFolderPaths.has(parsed.path)) {
        continue
      }
      if (parentOf(draftId) === parentId) {
        const label = parsed.path.slice(folderPath.length).replace(/\/$/, '')
        names.push({ id: draftId, path: parsed.path, name: label })
      }
    }
    names.sort((a, b) => a.name.localeCompare(b.name))
    return names.map((entry) => folderTreeItem(scope, entry.path, entry.name))
  }

  function folderTreeItem(scope: WorkspaceScope, folderPath: string, label: string): TreeItem {
    const id = treeId(scope, folderPath)
    const item: ScopedItem = { scope, path: folderPath, folder: true }
    const state = folderStatus(scope, folderPath)
    return {
      id,
      label,
      icon: 'folder',
      openIcon: 'folder-open',
      branch: true,
      ...state,
      actions: (
        <>
          <MenuItem onClick={() => setDialog({ kind: 'new-file', scope, folder: folderPath })}>
            <Icon name="file-new" />
            New file
          </MenuItem>
          <MenuItem onClick={() => setDialog({ kind: 'new-folder', scope, folder: folderPath })}>
            <Icon name="folder-new" />
            New folder
          </MenuItem>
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

  function folderStatus(
    scope: WorkspaceScope,
    folderPath: string,
  ): { status?: TreeStatus; children?: TreeItem[]; emptyLabel?: string } {
    if (scope === 'mine' && !mine) {
      return {
        children: [],
        emptyLabel: 'Only signed-in project members have a private workspace.',
      }
    }
    if (isDraftOnly(scope, folderPath)) {
      return {
        children: draftChildrenOf(scope, folderPath, new Set()),
        emptyLabel: 'Empty folder. Save a file here to keep it.',
      }
    }
    const id = treeId(scope, folderPath)
    const listing = listingOf.get(id)
    if (!listing) {
      return {}
    }
    if (listing.isError) {
      return { status: { error: listing.error, retry: () => void listing.refetch() } }
    }
    if (listing.isPending) {
      return { status: 'loading' }
    }
    const serverEntries = listing.data.entries
    const serverFolderPaths = new Set(
      serverEntries.filter((entry) => entry.folder).map((entry) => entry.path),
    )
    const drafts = draftChildrenOf(scope, folderPath, serverFolderPaths)
    const serverFolders = serverEntries
      .filter((entry) => entry.folder)
      .map((entry) => folderTreeItem(scope, entry.path, entry.name.replace(/\/$/, '')))
    const combinedFolders = [...serverFolders, ...drafts].sort((a, b) =>
      a.label.localeCompare(b.label),
    )
    const files = serverEntries
      .filter((entry) => !entry.folder)
      .map((entry): TreeItem => {
        const item: ScopedItem = { scope, path: entry.path, folder: false }
        return {
          id: treeId(scope, entry.path),
          label: entry.name,
          icon: 'file',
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
      })
    return { children: [...combinedFolders, ...files] }
  }

  const rootItems: TreeItem[] = ROOTS.map((scope) => {
    const hasWorkspace = workspaceOf(scope) !== undefined
    return {
      id: treeId(scope),
      label: scopeLabel(scope),
      icon: 'folder',
      openIcon: 'folder-open',
      branch: true,
      ...folderStatus(scope, ''),
      actions: hasWorkspace ? (
        <>
          <MenuItem onClick={() => setDialog({ kind: 'new-file', scope, folder: '' })}>
            <Icon name="file-new" />
            New file
          </MenuItem>
          <MenuItem onClick={() => setDialog({ kind: 'new-folder', scope, folder: '' })}>
            <Icon name="folder-new" />
            New folder
          </MenuItem>
        </>
      ) : undefined,
    }
  })

  function checkLocalFolderConflict(scope: WorkspaceScope, folderPath: string): string | null {
    const folderId = treeId(scope, folderPath)
    if (draftFolders.has(folderId)) {
      return `Folder '${folderPath}' already exists.`
    }
    const targetNoSlash = folderPath.slice(0, -1)
    for (const [readId, listing] of listingOf.entries()) {
      const parsed = parseTreeId(readId)
      if (!parsed || parsed.scope !== scope || !listing.data) {
        continue
      }
      for (const entry of listing.data.entries) {
        if (entry.folder && entry.path === folderPath) {
          return `Folder '${folderPath}' already exists.`
        }
        if (!entry.folder) {
          if (entry.path === targetNoSlash) {
            return `'${entry.path}' is a file.`
          }
          if (folderPath.startsWith(`${entry.path}/`)) {
            return `'${entry.path}' is a file, so it cannot hold '${folderPath}'.`
          }
        }
      }
    }
    return null
  }

  const target = defaultTarget()

  return (
    <div className="flex min-h-0 flex-col gap-2">
      <div className="flex flex-wrap gap-2">
        <FilterInput
          label="Filter files"
          value={filter}
          onChange={setFilter}
          className="min-w-0 flex-1"
        />
        <Button
          type="button"
          variant="quiet"
          size="sm"
          onClick={() => setDialog({ kind: 'new-file', ...target })}
        >
          <Icon name="file-new" />
          New file
        </Button>
        <Button
          type="button"
          variant="quiet"
          size="sm"
          onClick={() => setDialog({ kind: 'new-folder', ...target })}
        >
          <Icon name="folder-new" />
          New folder
        </Button>
      </div>
      <Tree
        ref={tree}
        label="Workspaces"
        items={rootItems}
        expanded={expanded}
        onExpandedChange={openFolders}
        selected={openFile}
        filter={filter}
        onActivate={(entry) => {
          const item = parseTreeId(entry.id)
          if (!item) {
            return
          }
          setCurrent(item)
          if (!item.folder) {
            onOpen(entry.id)
          }
        }}
        onItemKeyDown={(event, entry) => {
          const item = parseTreeId(entry.id)
          if (!item || item.path === '') {
            return
          }
          if (event.key === 'F2' || event.key === 'Delete') {
            event.preventDefault()
            act(event.key === 'F2' ? 'move' : 'delete', item)
          }
        }}
        className="min-h-0 flex-1 overflow-auto"
      />
      {dialog?.kind === 'new-file' && (
        <NewFileDialog
          project={project}
          mine={mine}
          shared={shared}
          initialScope={dialog.scope}
          initialFolder={dialog.folder}
          finalFocus={finalFocus}
          onClose={() => setDialog(null)}
          onCreated={(scope, path) => {
            const fullId = treeId(scope, path)
            // Backend now holds every ancestor folder of this file; drop matching console drafts.
            setDraftFolders((before) => {
              const ancestors = new Set(foldersOf(fullId))
              return new Set([...before].filter((id) => !ancestors.has(id)))
            })
            reveal(fullId)
            setCurrent({ scope, path, folder: false })
            onOpen(fullId)
          }}
        />
      )}
      {dialog?.kind === 'new-folder' && (
        <NewFolderDialog
          hasMine={mine !== undefined}
          initialScope={dialog.scope}
          initialFolder={dialog.folder}
          finalFocus={finalFocus}
          onValidate={checkLocalFolderConflict}
          onClose={() => setDialog(null)}
          onCreated={(scope, folderPath) => {
            const fullId = treeId(scope, folderPath)
            const ancestors = foldersOf(fullId)
            setDraftFolders((before) => new Set([...before, ...ancestors, fullId]))
            openFolders(new Set([...expanded, ...ancestors, fullId]))
            setCurrent({ scope, path: folderPath, folder: true })
          }}
        />
      )}
      {dialog?.kind === 'move' && workspaceOf(dialog.item.scope) && (
        <MoveDialog
          workspace={{ project, id: workspaceOf(dialog.item.scope)!.id }}
          finalFocus={finalFocus}
          item={dialog.item}
          draftOnly={dialog.draftOnly}
          unsavedFile={unsavedFile}
          onValidateDraft={(folderPath) => checkLocalFolderConflict(dialog.item.scope, folderPath)}
          onClose={() => setDialog(null)}
          onMoved={(to) => {
            const path = dialog.item.folder ? `${to.replace(/\/$/, '')}/` : to
            const fromId = treeId(dialog.item.scope, dialog.item.path)
            const toId = treeId(dialog.item.scope, path)
            if (dialog.item.folder) {
              setDraftFolders((before) => {
                const next = new Set<string>()
                for (const id of before) {
                  if (id.startsWith(fromId)) {
                    next.add(toId + id.slice(fromId.length))
                  } else {
                    next.add(id)
                  }
                }
                if (dialog.draftOnly) {
                  for (const ancestor of foldersOf(toId)) {
                    if (ancestor !== `${dialog.item.scope}/` && !isServerFolder(dialog.item.scope, ancestor.slice(`${dialog.item.scope}/`.length))) {
                      next.add(ancestor)
                    }
                  }
                  next.add(toId)
                }
                return next
              })
            }
            const nextExpanded = new Set([...expanded, ...foldersOf(toId)])
            if (dialog.item.folder && expanded.has(fromId)) {
              nextExpanded.delete(fromId)
              nextExpanded.add(toId)
            }
            openFolders(nextExpanded)
            setCurrent({ scope: dialog.item.scope, path, folder: dialog.item.folder })
            onMoved(dialog.item, path)
          }}
        />
      )}
      {dialog?.kind === 'delete' && workspaceOf(dialog.item.scope) && (
        <DeleteDialog
          workspace={{ project, id: workspaceOf(dialog.item.scope)!.id }}
          finalFocus={finalFocus}
          item={dialog.item}
          draftOnly={dialog.draftOnly}
          onClose={() => setDialog(null)}
          onDeleted={() => {
            const removedId = treeId(dialog.item.scope, dialog.item.path)
            if (dialog.item.folder) {
              setDraftFolders(
                (before) => new Set([...before].filter((id) => !id.startsWith(removedId))),
              )
            }
            setCurrent(null)
            onDeleted(dialog.item)
          }}
        />
      )}
    </div>
  )
}

function WorkspaceField({
  scope,
  hasMine,
  onChange,
}: {
  scope: WorkspaceScope
  hasMine: boolean
  onChange: (scope: WorkspaceScope) => void
}) {
  if (!hasMine) {
    return null
  }
  return (
    <Field>
      <FieldLabel>Workspace</FieldLabel>
      <Select
        aria-label="Workspace"
        value={scope}
        onValueChange={onChange}
        options={[
          { value: 'mine', label: 'Mine' },
          { value: 'shared', label: 'Shared' },
        ]}
      />
    </Field>
  )
}

function NewFileDialog({
  project,
  mine,
  shared,
  initialScope,
  initialFolder,
  finalFocus,
  onClose,
  onCreated,
}: {
  project: string
  mine: Workspace | undefined
  shared: Workspace
  initialScope: WorkspaceScope
  initialFolder: string
  /** Where the focus goes when it closes: the tree. */
  finalFocus: FinalFocus
  onClose: () => void
  onCreated: (scope: WorkspaceScope, path: string) => void
}) {
  const { data: types } = useSuspenseQuery(fileTypesQuery())
  const [scope, setScope] = useState<WorkspaceScope>(
    initialScope === 'mine' && mine ? 'mine' : 'shared',
  )
  const [path, setPath] = useState(initialFolder)
  const target = scope === 'mine' && mine ? mine : shared
  const create = useCreateFile({ project, id: target.id })

  function onScopeChange(next: WorkspaceScope) {
    setScope(next)
    if (path === initialFolder) {
      setPath('')
    }
    create.reset()
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    create.mutate(
      { path },
      {
        onSuccess: (file) => {
          onClose()
          onCreated(scope, file.path)
        },
      },
    )
  }

  return (
    <AlertDialog open onOpenChange={(open) => !open && onClose()}>
      <AlertDialogContent finalFocus={finalFocus}>
        <AlertDialogTitle>New file</AlertDialogTitle>
        <form onSubmit={onSubmit}>
          <WorkspaceField scope={scope} hasMine={mine !== undefined} onChange={onScopeChange} />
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

function NewFolderDialog({
  hasMine,
  initialScope,
  initialFolder,
  finalFocus,
  onValidate,
  onClose,
  onCreated,
}: {
  hasMine: boolean
  initialScope: WorkspaceScope
  initialFolder: string
  /** Where the focus goes when it closes: the tree. */
  finalFocus: FinalFocus
  onValidate: (scope: WorkspaceScope, folderPath: string) => string | null
  onClose: () => void
  onCreated: (scope: WorkspaceScope, folderPath: string) => void
}) {
  const [scope, setScope] = useState<WorkspaceScope>(
    initialScope === 'mine' && hasMine ? 'mine' : 'shared',
  )
  const [path, setPath] = useState(initialFolder)
  const [error, setError] = useState<string | null>(null)

  function onScopeChange(next: WorkspaceScope) {
    setScope(next)
    if (path === initialFolder) {
      setPath('')
    }
    setError(null)
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const checked = checkFolderInput(path)
    if ('error' in checked) {
      setError(checked.error)
      return
    }
    const conflict = onValidate(scope, checked.folder)
    if (conflict) {
      setError(conflict)
      return
    }
    onClose()
    onCreated(scope, checked.folder)
  }

  return (
    <AlertDialog open onOpenChange={(open) => !open && onClose()}>
      <AlertDialogContent finalFocus={finalFocus}>
        <AlertDialogTitle>New folder</AlertDialogTitle>
        <form onSubmit={onSubmit}>
          <WorkspaceField scope={scope} hasMine={hasMine} onChange={onScopeChange} />
          <Field>
            <FieldLabel>Path</FieldLabel>
            <FieldInput
              required
              autoFocus
              autoComplete="off"
              spellCheck={false}
              placeholder="reports"
              value={path}
              onChange={(event) => {
                setPath(event.target.value)
                setError(null)
              }}
            />
            <FieldDescription>
              Lives only in the console until a file is saved in it.
            </FieldDescription>
          </Field>
          {error && (
            <p role="alert" className="m-0 text-sm text-danger">
              {error}
            </p>
          )}
          <AlertDialogActions>
            <AlertDialogClose render={<Button type="button" variant="quiet" />}>
              Cancel
            </AlertDialogClose>
            <Button type="submit">Create folder</Button>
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
  draftOnly,
  unsavedFile,
  onValidateDraft,
  onClose,
  onMoved,
}: {
  workspace: WorkspaceRef
  /** Where the focus goes when it closes: the tree. */
  finalFocus: FinalFocus
  item: ScopedItem
  draftOnly: boolean
  unsavedFile: string | undefined
  onValidateDraft: (folderPath: string) => string | null
  onClose: () => void
  onMoved: (to: string) => void
}) {
  const move = useMove(workspace)
  const from = item.path.replace(/\/$/, '')
  const [to, setTo] = useState(from)
  const [draftError, setDraftError] = useState<string | null>(null)
  const what = item.folder ? 'folder' : 'file'
  const itemId = treeId(item.scope, item.path)
  const holdsUnsaved =
    unsavedFile !== undefined &&
    (item.folder ? unsavedFile.startsWith(itemId) : unsavedFile === itemId)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (draftOnly) {
      const checked = checkFolderInput(to)
      if ('error' in checked) {
        setDraftError(checked.error)
        return
      }
      if (checked.folder.startsWith(item.path)) {
        setDraftError('A folder cannot move into itself.')
        return
      }
      const conflict = onValidateDraft(checked.folder)
      if (conflict) {
        setDraftError(conflict)
        return
      }
      onClose()
      const cleanTo = checked.folder.slice(0, -1)
      toast.add({ title: `Moved ${from} to ${cleanTo}.` })
      onMoved(cleanTo)
      return
    }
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
              onChange={(event) => {
                setTo(event.target.value)
                setDraftError(null)
              }}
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
          {draftError ? (
            <p role="alert" className="m-0 text-sm text-danger">
              {draftError}
            </p>
          ) : (
            <ErrorMessage error={move.error} />
          )}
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
  draftOnly,
  onClose,
  onDeleted,
}: {
  workspace: WorkspaceRef
  /** Where the focus goes when it closes: the tree. */
  finalFocus: FinalFocus
  item: ScopedItem
  draftOnly: boolean
  onClose: () => void
  onDeleted: () => void
}) {
  const remove = useDelete(workspace)
  const what = item.folder ? 'folder' : 'file'

  function onDelete() {
    if (draftOnly) {
      onClose()
      toast.add({ title: `Deleted folder ${item.path}.` })
      onDeleted()
      return
    }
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
          {draftOnly ? (
            <>
              This removes empty folder <code>{item.path}</code> from the tree.
            </>
          ) : item.folder ? (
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
