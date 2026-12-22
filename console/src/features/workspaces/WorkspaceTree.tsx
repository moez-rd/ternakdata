import { useQuery } from '@tanstack/react-query'
import { useState, type Ref } from 'react'
import type { Workspace } from '@/api/client'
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
  workspaceLabel,
} from '@/features/workspaces/workspacePaths'

/**
 * Renders the project's Workspace tree (`ui/Tree`) from the `WorkspaceExplorer` snapshot.
 * All folder loading, empty-folder state, inline editing, and unsaved guards live in the explorer.
 */
export function WorkspaceTree({
  workspaces,
  onRename,
  onDelete,
  treeRef,
}: {
  workspaces: readonly Workspace[]
  /** Rename or Delete of a workspace the caller may manage. */
  onRename: (workspace: Workspace) => void
  onDelete: (workspace: Workspace) => void
  treeRef?: Ref<HTMLUListElement>
}) {
  const explorer = useWorkspaceExplorer()
  const snapshot = useWorkspaceExplorerState()
  const { data: me } = useQuery(meQuery())
  const [filter, setFilter] = useState('')
  const nodesById = new Map<string, ExplorerNode>()

  /** The workspace of a root that the caller may rename and delete. */
  function managed(node: ExplorerNode): Workspace | undefined {
    return node.kind === 'root'
      ? workspaces.find(({ id, can_manage }) => id === node.workspace && can_manage)
      : undefined
  }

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
    workspace: string,
    folder: string,
  ): TreeStatus | undefined {
    if (status === 'loading') {
      return 'loading'
    }
    if (typeof status === 'object') {
      return {
        error: status.error,
        retry: () => void explorer.retryFolder(workspace, folder),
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
        ? { workspace: node.workspace, folder: '' }
        : node.kind === 'folder'
          ? { workspace: node.item.workspace, folder: node.item.path }
          : null
    const item = node.kind === 'folder' || node.kind === 'file' ? node.item : null
    const workspace = managed(node)

    return (
      <>
        {permissions.canCreate && target && (
          <>
            {explorer.fileTypes.map((type) => (
              <MenuItem
                key={type.extension}
                onClick={() => explorer.startNewFile(type.extension, target.workspace, target.folder)}
              >
                <Icon name={fileIcon(type.extension)} />
                {newFileLabel(type)}
              </MenuItem>
            ))}
            <MenuSeparator />
            <MenuItem onClick={() => explorer.startNewFolder(target.workspace, target.folder)}>
              <Icon name="folder-new" />
              New folder
            </MenuItem>
            <MenuItem onClick={() => explorer.openUpload(target.workspace, target.folder)}>
              <Icon name="upload" />
              Upload
            </MenuItem>
          </>
        )}
        {permissions.canCreate && (permissions.canRename || permissions.canMove) && (
          <MenuSeparator />
        )}
        {workspace && (
          <>
            <MenuSeparator />
            <MenuItem onClick={() => onRename(workspace)}>
              <Icon name="rename" />
              Rename
            </MenuItem>
            <MenuSeparator />
            <MenuItem
              className="text-danger data-[highlighted]:text-danger"
              onClick={() => onDelete(workspace)}
            >
              <Icon name="delete" />
              Delete
            </MenuItem>
          </>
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
      case 'root': {
        const workspace = workspaces.find(({ id }) => id === node.workspace)
        return {
          id: node.id,
          label: workspace ? workspaceLabel(workspace, me) : '',
          // A shared one may have the same name.
          trailing: workspace?.private && !workspace.builtin ? 'Private' : undefined,
          icon: workspace?.private ? 'workspace-private' : 'workspace-shared',
          branch: true,
          status: toStatus(node.status, node.workspace, ''),
          emptyLabel: node.emptyLabel,
          children:
            node.status === 'idle' && node.children.length === 0
              ? undefined
              : node.children.map(toTreeItem),
          actions: renderActions(node),
        }
      }
      case 'folder':
        return {
          id: node.id,
          label: node.label,
          icon: 'folder',
          openIcon: 'folder-open',
          branch: true,
          status: toStatus(node.status, node.item.workspace, node.item.path),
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
          const workspace = node && managed(node)
          if (workspace && event.key === 'F2') {
            event.preventDefault()
            onRename(workspace)
          } else if (workspace && event.key === 'Delete') {
            event.preventDefault()
            onDelete(workspace)
          }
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
