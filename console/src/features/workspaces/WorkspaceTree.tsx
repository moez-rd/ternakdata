import { useQuery } from '@tanstack/react-query'
import { useState, type Ref } from 'react'
import { meQuery } from '@/api/me'
import { Icon } from '@/components/Icon'
import { FilterInput } from '@/components/ui/FilterInput'
import { MenuItem, MenuSeparator } from '@/components/ui/Menu'
import { Tree, type TreeInlineEdit, type TreeItem, type TreeStatus } from '@/components/ui/Tree'
import type {
  ExplorerFolderStatus,
  ExplorerInlineEdit,
  ExplorerNode,
} from '@/features/workspaces/workspaceExplorer'
import {
  useWorkspaceExplorer,
  useWorkspaceExplorerState,
} from '@/features/workspaces/workspaceExplorerContext'
import {
  fileIcon,
  newFileLabel,
  parseTreeId,
  scopeLabel,
  type WorkspaceScope,
} from '@/features/workspaces/workspacePaths'

/**
 * Renders the project's Workspace tree (`ui/Tree`) from the `WorkspaceExplorer` snapshot.
 * All folder loading, empty-folder state, inline editing, and unsaved guards live in the explorer.
 */
export function WorkspaceTree({ treeRef }: { treeRef?: Ref<HTMLUListElement> }) {
  const explorer = useWorkspaceExplorer()
  const snapshot = useWorkspaceExplorerState()
  const { data: me } = useQuery(meQuery())
  const [filter, setFilter] = useState('')
  const nodesById = new Map<string, ExplorerNode>()

  function toInlineEdit(edit?: ExplorerInlineEdit): TreeInlineEdit | undefined {
    if (!edit) {
      return undefined
    }
    return {
      ...edit,
      onSubmit: (value) => void explorer.submitInline(value),
      onCancel: () => explorer.cancelInline(),
      onValueChange: () => explorer.clearError(),
    }
  }

  function toStatus(
    status: ExplorerFolderStatus,
    scope: WorkspaceScope,
    folder: string,
  ): TreeStatus | undefined {
    if (status === 'loading') {
      return 'loading'
    }
    if (typeof status === 'object') {
      return {
        error: status.error,
        retry: () => void explorer.retryFolder(scope, folder),
      }
    }
    return undefined
  }

  function renderActions(node: ExplorerNode) {
    const { permissions } = node
    if (
      !permissions.canCreate &&
      !permissions.canRename &&
      !permissions.canMove &&
      !permissions.canDelete
    ) {
      return undefined
    }
    const target =
      node.kind === 'root'
        ? { scope: node.scope, folder: '' }
        : node.kind === 'folder'
          ? { scope: node.item.scope, folder: node.item.path }
          : null
    const item = node.kind === 'folder' || node.kind === 'file' ? node.item : null

    return (
      <>
        {permissions.canCreate && target && (
          <>
            {explorer.fileTypes.map((type) => (
              <MenuItem
                key={type.extension}
                onClick={() => explorer.startNewFile(type.extension, target.scope, target.folder)}
              >
                <Icon name={fileIcon(type.extension)} />
                {newFileLabel(type)}
              </MenuItem>
            ))}
            <MenuSeparator />
            <MenuItem onClick={() => explorer.startNewFolder(target.scope, target.folder)}>
              <Icon name="folder-new" />
              New folder
            </MenuItem>
            <MenuItem onClick={() => explorer.openUpload(target.scope, target.folder)}>
              <Icon name="upload" />
              Upload
            </MenuItem>
          </>
        )}
        {permissions.canCreate && (permissions.canRename || permissions.canMove) && (
          <MenuSeparator />
        )}
        {item && permissions.canRename && (
          <MenuItem onClick={() => explorer.startRename(item)}>
            <Icon name="rename" />
            Rename
          </MenuItem>
        )}
        {item && permissions.canMove && (
          <MenuItem onClick={() => explorer.openMove(item)}>
            <Icon name="folder" />
            Move
          </MenuItem>
        )}
        {item && permissions.canDelete && (
          <>
            <MenuSeparator />
            <MenuItem
              className="text-danger data-[highlighted]:text-danger"
              onClick={() => explorer.openDelete(item)}
            >
              <Icon name="delete" />
              Delete
            </MenuItem>
          </>
        )}
      </>
    )
  }

  function toTreeItem(node: ExplorerNode): TreeItem {
    nodesById.set(node.id, node)
    switch (node.kind) {
      case 'root':
        return {
          id: node.id,
          label: scopeLabel(node.scope, me),
          icon: 'folder',
          openIcon: 'folder-open',
          branch: true,
          status: toStatus(node.status, node.scope, ''),
          emptyLabel: node.emptyLabel,
          children:
            node.status === 'idle' && node.children.length === 0
              ? undefined
              : node.children.map(toTreeItem),
          actions: renderActions(node),
        }
      case 'folder':
        return {
          id: node.id,
          label: node.label,
          icon: 'folder',
          openIcon: 'folder-open',
          branch: true,
          status: toStatus(node.status, node.item.scope, node.item.path),
          emptyLabel: node.emptyLabel,
          inlineEdit: toInlineEdit(node.inlineEdit),
          children:
            node.status === 'idle' && node.children.length === 0
              ? undefined
              : node.children.map(toTreeItem),
          actions: renderActions(node),
        }
      case 'file':
        return {
          id: node.id,
          label: node.label,
          icon: fileIcon(node.fileType),
          inlineEdit: toInlineEdit(node.inlineEdit),
          actions: renderActions(node),
        }
      case 'inline-new':
        return {
          id: node.id,
          label: node.label,
          icon: node.target === 'folder' ? 'folder' : fileIcon(node.extension),
          inlineEdit: toInlineEdit(node.inlineEdit),
        }
    }
  }

  return (
    <div className="flex flex-col gap-2">
      <FilterInput label="Filter files" value={filter} onChange={setFilter} />
      <Tree
        ref={treeRef}
        label="Files"
        items={snapshot.roots.map(toTreeItem)}
        expanded={snapshot.expanded}
        onExpandedChange={(next) => void explorer.setExpanded(next)}
        selected={snapshot.openFile}
        filter={filter}
        onActivate={(entry) => {
          const item = parseTreeId(entry.id)
          if (item) {
            explorer.activate(item)
          }
        }}
        onItemKeyDown={(event, entry) => {
          const node = nodesById.get(entry.id)
          if (!node || (node.kind !== 'folder' && node.kind !== 'file')) {
            return
          }
          if (event.key === 'F2' && node.permissions.canRename) {
            event.preventDefault()
            explorer.startRename(node.item)
          } else if (event.key === 'Delete' && node.permissions.canDelete) {
            event.preventDefault()
            explorer.openDelete(node.item)
          }
        }}
      />
    </div>
  )
}
