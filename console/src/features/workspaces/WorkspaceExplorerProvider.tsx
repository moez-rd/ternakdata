import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type ReactNode } from 'react'
import type { FileType, Workspace } from '@/api/client'
import {
  createWorkspaceExplorer,
  type ExplorerEffect,
} from '@/features/workspaces/workspaceExplorer'
import { WorkspaceExplorerContext } from '@/features/workspaces/workspaceExplorerContext'
import { sharedWorkspaceId } from '@/features/workspaces/workspacePaths'
import { createQueryWorkspaceStorage } from '@/features/workspaces/workspaceStorage'

export interface WorkspaceExplorerProviderProps {
  project: string
  /** In the tree's order. */
  workspaces: readonly Workspace[]
  fileTypes: readonly FileType[]
  openFile: string | undefined
  onEffect: (effect: ExplorerEffect) => void
  children: ReactNode
}

/** New items go into the caller's built-in private workspace while nothing is picked. */
function homeOf(workspaces: readonly Workspace[]): string {
  const own = workspaces.find((workspace) => workspace.private && workspace.builtin)
  return own?.id ?? sharedWorkspaceId(workspaces)
}

/** Keeps one explorer while it is mounted: give it a `key` to start another project's. */
export function WorkspaceExplorerProvider({
  project,
  workspaces,
  fileTypes,
  openFile,
  onEffect,
  children,
}: WorkspaceExplorerProviderProps) {
  const queryClient = useQueryClient()
  const [explorer] = useState(() =>
    createWorkspaceExplorer({
      storage: createQueryWorkspaceStorage({ queryClient, project }),
      fileTypes,
      workspaces: workspaces.map((workspace) => workspace.id),
      home: homeOf(workspaces),
      onEffect,
    }),
  )

  useEffect(() => {
    void explorer.syncWorkspaces(
      workspaces.map((workspace) => workspace.id),
      homeOf(workspaces),
    )
  }, [explorer, workspaces])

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
