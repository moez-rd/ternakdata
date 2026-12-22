import type { QueryClient } from '@tanstack/react-query'
import {
  createWorkspaceFile,
  deleteWorkspaceItem,
  folderQuery,
  moveWorkspaceItem,
  workspaceFoldersKey,
  type WorkspaceRef,
} from '@/features/workspaces/api'
import type { WorkspaceStorage } from '@/features/workspaces/workspaceExplorer'

/**
 * Production adapter at the `WorkspaceStorage` seam: delegates reads and mutations to
 * `workspaces/api.ts` through TanStack Query so cross-route caches stay in sync.
 */
export function createQueryWorkspaceStorage({
  queryClient,
  project,
}: {
  queryClient: QueryClient
  project: string
}): WorkspaceStorage {
  const refOf = (workspace: string): WorkspaceRef => ({ project, id: workspace })

  return {
    async listFolder(workspace, folder, options) {
      if (options?.signal?.aborted) {
        throw new DOMException('Aborted', 'AbortError')
      }
      const ref = refOf(workspace)
      const query = folderQuery(ref, folder)
      const result = options?.force
        ? await queryClient.fetchQuery({ ...query, staleTime: 0 })
        : await queryClient.ensureQueryData(query)
      return result.entries
    },

    async createFile(workspace, path, content) {
      const ref = refOf(workspace)
      const created = await createWorkspaceFile(ref, path, content)
      await queryClient.invalidateQueries({ queryKey: workspaceFoldersKey(ref) })
      return { path: created.path }
    },

    async moveItem(workspace, from, to, folder) {
      const ref = refOf(workspace)
      await moveWorkspaceItem(ref, from, to, folder)
      await queryClient.invalidateQueries({ queryKey: workspaceFoldersKey(ref) })
    },

    async deleteItem(workspace, path, folder) {
      const ref = refOf(workspace)
      await deleteWorkspaceItem(ref, path, folder)
      await queryClient.invalidateQueries({ queryKey: workspaceFoldersKey(ref) })
    },
  }
}
