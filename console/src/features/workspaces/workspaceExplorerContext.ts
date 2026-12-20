import { createContext, useContext, useSyncExternalStore } from 'react'
import type {
  WorkspaceExplorer,
  WorkspaceExplorerSnapshot,
} from '@/features/workspaces/workspaceExplorer'

export const WorkspaceExplorerContext = createContext<WorkspaceExplorer | null>(null)

/** Stable `WorkspaceExplorer` reference; never re-renders the caller on state changes. */
export function useWorkspaceExplorer(): WorkspaceExplorer {
  const explorer = useContext(WorkspaceExplorerContext)
  if (!explorer) {
    throw new Error('useWorkspaceExplorer must be used inside WorkspaceExplorerProvider')
  }
  return explorer
}

/** Subscribes to the explorer snapshot (or a referentially stable slice) via `useSyncExternalStore`. */
export function useWorkspaceExplorerState(): WorkspaceExplorerSnapshot
export function useWorkspaceExplorerState<T>(
  selector: (snapshot: WorkspaceExplorerSnapshot) => T,
): T
export function useWorkspaceExplorerState<T>(
  selector?: (snapshot: WorkspaceExplorerSnapshot) => T,
): WorkspaceExplorerSnapshot | T {
  const explorer = useWorkspaceExplorer()
  return useSyncExternalStore(explorer.subscribe, () => {
    const snap = explorer.getSnapshot()
    return selector ? selector(snap) : snap
  })
}
