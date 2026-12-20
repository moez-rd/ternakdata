import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, type ReactNode } from 'react'
import type { FileType, Workspace } from '@/api/client'
import {
  createWorkspaceExplorer,
  type ExplorerEffect,
} from '@/features/workspaces/workspaceExplorer'
import { WorkspaceExplorerContext } from '@/features/workspaces/workspaceExplorerContext'
import { createQueryWorkspaceStorage } from '@/features/workspaces/workspaceStorage'
import type { WorkspaceScope } from '@/features/workspaces/workspacePaths'

export interface WorkspaceExplorerProviderProps {
  project: string
  shared: Workspace
  mine: Workspace | undefined
  fileTypes: readonly FileType[]
  openFile: string | undefined
  /** Keep referentially stable (e.g. `useCallback`) so the explorer instance is preserved. */
  onEffect: (effect: ExplorerEffect) => void
  children: ReactNode
}

export function WorkspaceExplorerProvider({
  project,
  shared,
  mine,
  fileTypes,
  openFile,
  onEffect,
  children,
}: WorkspaceExplorerProviderProps) {
  const queryClient = useQueryClient()

  const explorer = useMemo(() => {
    const scopes: WorkspaceScope[] = mine ? ['shared', 'mine'] : ['shared']
    return createWorkspaceExplorer({
      storage: createQueryWorkspaceStorage({ queryClient, project, shared, mine }),
      fileTypes,
      scopes,
      onEffect,
    })
  }, [project, shared, mine, fileTypes, queryClient, onEffect])

  useEffect(() => {
    void explorer.syncOpenFile(openFile)
  }, [explorer, openFile])

  useEffect(() => () => explorer.dispose(), [explorer])

  return (
    <WorkspaceExplorerContext.Provider value={explorer}>
      {children}
    </WorkspaceExplorerContext.Provider>
  )
}
