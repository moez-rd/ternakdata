import { useQueries } from '@tanstack/react-query'
import { useState, type Ref } from 'react'
import type { Workspace } from '@/api/client'
import { Icon, type IconName } from '@/components/Icon'
import { FilterInput } from '@/components/ui/FilterInput'
import { MenuItem, MenuSeparator } from '@/components/ui/Menu'
import { Tree, type TreeItem, type TreeStatus } from '@/components/ui/Tree'
import { folderQuery } from '@/features/workspaces/api'
import { useWorkspaceActions } from '@/features/workspaces/workspaceActions'
import {
  foldersOf,
  parentOf,
  parseTreeId,
  scopeLabel,
  treeId,
  type ScopedItem,
  type WorkspaceScope,
} from '@/features/workspaces/workspacePaths'

const ROOTS: readonly WorkspaceScope[] = ['mine', 'shared']

const FILE_ICONS: Record<string, IconName> = {
  '.sql': 'file-sql',
  '.py': 'file-py',
  '.txt': 'file-txt',
  '.ipynb': 'notebook',
}

/**
 * The project's workspaces in one tree (`ui/Tree`) with two roots (`Mine` and `Shared`).
 * Each folder is read when first opened; empty folders created in the console stay here
 * until a file is saved in them.
 */
export function WorkspaceTree({
  project,
  mine,
  shared,
  openFile,
  draftFolders,
  expanded,
  onExpandedChange,
  onActivateItem,
  treeRef,
  onRegisterHelpers,
}: {
  project: string
  mine: Workspace | undefined
  shared: Workspace
  openFile: string | undefined
  draftFolders: ReadonlySet<string>
  expanded: ReadonlySet<string>
  onExpandedChange: (next: Set<string>) => void
  onActivateItem: (item: ScopedItem, id: string) => void
  treeRef?: Ref<HTMLUListElement>
  onRegisterHelpers?: (helpers: {
    checkConflict: (scope: WorkspaceScope, folderPath: string) => string | null
    isServerFolder: (scope: WorkspaceScope, folderPath: string) => boolean
    markRead: (ids: string[]) => void
  }) => void
}) {
  const actions = useWorkspaceActions()
  const [filter, setFilter] = useState('')
  const workspaceOf = (scope: WorkspaceScope): Workspace | undefined =>
    scope === 'mine' ? mine : shared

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

  const [readState, setReadState] = useState(() => ({
    read: initialRead(),
    revealed: openFile,
  }))

  // A newly navigated file URL expands and reads the folders holding it.
  if (readState.revealed !== openFile) {
    const openAncestors = openFile ? foldersOf(openFile) : []
    const readable = openAncestors.filter((id) => {
      const parsed = parseTreeId(id)
      return parsed !== null && workspaceOf(parsed.scope) !== undefined && !draftFolders.has(id)
    })
    setReadState({
      read: new Set([...readState.read, ...readable]),
      revealed: openFile,
    })
    if (openAncestors.length > 0 && openAncestors.some((id) => !expanded.has(id))) {
      onExpandedChange(new Set([...expanded, ...openAncestors]))
    }
  }

  const readIds = [...readState.read].filter((id) => {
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

  onRegisterHelpers?.({
    checkConflict: checkLocalFolderConflict,
    isServerFolder,
    markRead: (ids) => {
      const readable = ids.filter((id) => {
        const parsed = parseTreeId(id)
        return parsed !== null && workspaceOf(parsed.scope) !== undefined && !isDraftOnly(parsed.scope, parsed.path)
      })
      if (readable.some((id) => !readState.read.has(id))) {
        setReadState((before) => ({ ...before, read: new Set([...before.read, ...readable]) }))
      }
    },
  })

  function handleExpandedChange(next: Set<string>) {
    onExpandedChange(next)
    const added = [...next].filter((id) => {
      const parsed = parseTreeId(id)
      return (
        parsed !== null &&
        workspaceOf(parsed.scope) !== undefined &&
        !isDraftOnly(parsed.scope, parsed.path)
      )
    })
    if (added.some((id) => !readState.read.has(id))) {
      setReadState((before) => ({ ...before, read: new Set([...before.read, ...added]) }))
    }
  }

  function draftChildrenOf(
    scope: WorkspaceScope,
    folderPath: string,
    serverFolderPaths: Set<string>,
  ): TreeItem[] {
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
    const draftOnly = isDraftOnly(scope, folderPath)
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
          <MenuItem onClick={() => actions.openNew('new-file', scope, folderPath)}>
            <Icon name="file-new" />
            New file
          </MenuItem>
          <MenuItem onClick={() => actions.openNew('new-folder', scope, folderPath)}>
            <Icon name="folder-new" />
            New folder
          </MenuItem>
          <MenuItem onClick={() => actions.openNew('upload', scope, folderPath)}>
            <Icon name="upload" />
            Upload
          </MenuItem>
          <MenuSeparator />
          <MenuItem onClick={() => actions.openItemAction('rename', item, draftOnly)}>
            <Icon name="rename" />
            Rename
          </MenuItem>
          <MenuItem onClick={() => actions.openItemAction('move', item, draftOnly)}>
            <Icon name="folder" />
            Move
          </MenuItem>
          <MenuSeparator />
          <MenuItem
            className="text-danger data-[highlighted]:text-danger"
            onClick={() => actions.openItemAction('delete', item, draftOnly)}
          >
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
          icon: (entry.file_type && FILE_ICONS[entry.file_type]) || 'file',
          actions: (
            <>
              <MenuItem onClick={() => actions.openItemAction('rename', item, false)}>
                <Icon name="rename" />
                Rename
              </MenuItem>
              <MenuItem onClick={() => actions.openItemAction('move', item, false)}>
                <Icon name="folder" />
                Move
              </MenuItem>
              <MenuSeparator />
              <MenuItem
                className="text-danger data-[highlighted]:text-danger"
                onClick={() => actions.openItemAction('delete', item, false)}
              >
                <Icon name="delete" />
                Delete
              </MenuItem>
            </>
          ),
        }
      })
    return { children: [...combinedFolders, ...files], emptyLabel: 'Empty' }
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
          <MenuItem onClick={() => actions.openNew('new-file', scope, '')}>
            <Icon name="file-new" />
            New file
          </MenuItem>
          <MenuItem onClick={() => actions.openNew('new-folder', scope, '')}>
            <Icon name="folder-new" />
            New folder
          </MenuItem>
          <MenuItem onClick={() => actions.openNew('upload', scope, '')}>
            <Icon name="upload" />
            Upload
          </MenuItem>
        </>
      ) : undefined,
    }
  })

  return (
    <div className="flex flex-col gap-2">
      <FilterInput label="Filter files" value={filter} onChange={setFilter} />
      <Tree
        ref={treeRef}
        label="Files"
        items={rootItems}
        expanded={expanded}
        onExpandedChange={handleExpandedChange}
        selected={openFile}
        filter={filter}
        onActivate={(entry) => {
          const item = parseTreeId(entry.id)
          if (item) {
            onActivateItem(item, entry.id)
          }
        }}
        onItemKeyDown={(event, entry) => {
          const item = parseTreeId(entry.id)
          if (!item || item.path === '') {
            return
          }
          if (event.key === 'F2') {
            event.preventDefault()
            actions.openItemAction(
              'rename',
              item,
              item.folder && isDraftOnly(item.scope, item.path),
            )
          } else if (event.key === 'Delete') {
            event.preventDefault()
            actions.openItemAction(
              'delete',
              item,
              item.folder && isDraftOnly(item.scope, item.path),
            )
          }
        }}
      />
    </div>
  )
}
