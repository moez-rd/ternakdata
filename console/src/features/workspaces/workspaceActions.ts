import { createContext, useContext } from 'react'
import type { ScopedItem, WorkspaceScope } from '@/features/workspaces/workspacePaths'

export type WorkspaceDialog =
  | { kind: 'upload'; scope: WorkspaceScope; folder: string }
  | { kind: 'move' | 'delete'; item: ScopedItem; draftOnly: boolean }

export type WorkspaceInlineAction =
  | { kind: 'new-file'; scope: WorkspaceScope; folder: string; extension: string; initialName: string }
  | { kind: 'new-folder'; scope: WorkspaceScope; folder: string; initialName: string }
  | { kind: 'rename'; item: ScopedItem; draftOnly: boolean }

export interface WorkspaceActions {
  startNewFile: (extension: string, scope?: WorkspaceScope, folder?: string) => void
  startNewFolder: (scope?: WorkspaceScope, folder?: string) => void
  startRename: (item: ScopedItem, draftOnly?: boolean) => void
  openUpload: (scope?: WorkspaceScope, folder?: string) => void
  openItemAction: (kind: 'move' | 'delete', item: ScopedItem, draftOnly?: boolean) => void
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
