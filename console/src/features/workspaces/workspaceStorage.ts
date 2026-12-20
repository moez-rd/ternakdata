import type { QueryClient } from '@tanstack/react-query'
import type { Workspace } from '@/api/client'
import {
  createWorkspaceFile,
  deleteWorkspaceItem,
  folderQuery,
  moveWorkspaceItem,
  workspaceFoldersKey,
  type WorkspaceRef,
} from '@/features/workspaces/api'
import type { WorkspaceStorage } from '@/features/workspaces/workspaceExplorer'
import type { WorkspaceScope } from '@/features/workspaces/workspacePaths'

/**
 * Production adapter at the `WorkspaceStorage` seam: delegates reads and mutations to
 * `workspaces/api.ts` through TanStack Query so cross-route caches stay in sync.
 */
export function createQueryWorkspaceStorage({
  queryClient,
  project,
  shared,
  mine,
}: {
  queryClient: QueryClient
  project: string
  shared: Workspace
  mine: Workspace | undefined
}): WorkspaceStorage {
  function refOf(scope: WorkspaceScope): WorkspaceRef {
    if (scope === 'mine') {
      if (!mine) {
        throw new Error('Private workspace is unavailable.')
      }
      return { project, id: mine.id }
    }
    return { project, id: shared.id }
  }

  return {
    async listFolder(scope, folder, options) {
      if (options?.signal?.aborted) {
        throw new DOMException('Aborted', 'AbortError')
      }
      const ref = refOf(scope)
      const query = folderQuery(ref, folder)
      const result = options?.force
        ? await queryClient.fetchQuery({ ...query, staleTime: 0 })
        : await queryClient.ensureQueryData(query)
      return result.entries
    },

    async createFile(scope, path, content) {
      const ref = refOf(scope)
      const created = await createWorkspaceFile(ref, path, content)
      await queryClient.invalidateQueries({ queryKey: workspaceFoldersKey(ref) })
      return { path: created.path }
    },

    async moveItem(scope, from, to, folder) {
      const ref = refOf(scope)
      await moveWorkspaceItem(ref, from, to, folder)
      await queryClient.invalidateQueries({ queryKey: workspaceFoldersKey(ref) })
    },

    async deleteItem(scope, path, folder) {
      const ref = refOf(scope)
      await deleteWorkspaceItem(ref, path, folder)
      await queryClient.invalidateQueries({ queryKey: workspaceFoldersKey(ref) })
    },
  }
}
