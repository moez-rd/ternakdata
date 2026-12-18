import { createContext, useContext } from 'react'
import type { ScopedItem, WorkspaceScope } from '@/features/workspaces/workspacePaths'

export type WorkspaceDialog =
  | { kind: 'new-file' | 'new-folder' | 'upload'; scope: WorkspaceScope; folder: string }
  | { kind: 'rename' | 'move' | 'delete'; item: ScopedItem; draftOnly: boolean }

export interface WorkspaceActions {
  openNew: (kind: 'new-file' | 'new-folder' | 'upload', scope?: WorkspaceScope, folder?: string) => void
  openItemAction: (kind: 'rename' | 'move' | 'delete', item: ScopedItem, draftOnly?: boolean) => void
  setUnsavedFile: (fileId: string | undefined) => void
}

export const WorkspaceActionsContext = createContext<WorkspaceActions | null>(null)

/** Actions opened from the workspace Explorer header, the tree rows, or the open editor's toolbar. */
export function useWorkspaceActions(): WorkspaceActions {
  const context = useContext(WorkspaceActionsContext)
  if (!context) {
    throw new Error('useWorkspaceActions must be used inside WorkspaceActionsContext')
  }
  return context
}
