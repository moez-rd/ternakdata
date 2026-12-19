import { queryOptions, useMutation, useQueryClient } from '@tanstack/react-query'
import { api, unwrap, type FileType, type WorkspaceFile } from '@/api/client'

// A workspace is addressed by its id; a path in it is relative, and a folder's path ends
// with "/" ("" is the workspace itself).
export type WorkspaceRef = { project: string; id: string }

const WORKSPACES = '/api/v1/projects/{project_slug}/workspaces'
const WORKSPACE = `${WORKSPACES}/{workspace_id}` as const

const pathParams = (ref: WorkspaceRef) => ({ project_slug: ref.project, workspace_id: ref.id })

/** The file types the control plane knows, which say how to edit each file. */
export const fileTypesQuery = () =>
  queryOptions({
    queryKey: ['workspace-file-types'],
    queryFn: () => unwrap(api.GET('/api/v1/workspace-file-types')),
    staleTime: Infinity,
  })

/** The file type of a file, as the control plane named it in `file_type`. */
export function findFileType(types: FileType[], extension: string | null): FileType | undefined {
  return types.find((type) => type.extension === extension)
}

export const workspacesQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'workspaces'],
    queryFn: () => unwrap(api.GET(WORKSPACES, { params: { path: { project_slug: project } } })),
  })

const workspaceKey = (ref: WorkspaceRef) => [...workspacesQuery(ref.project).queryKey, ref.id]

/** One level of a folder: its folders, then its files. */
export const folderQuery = (ref: WorkspaceRef, folder: string) =>
  queryOptions({
    queryKey: [...workspaceKey(ref), 'folders', folder],
    queryFn: () =>
      unwrap(
        api.GET(`${WORKSPACE}/folders`, {
          params: { path: pathParams(ref), query: { path: folder } },
        }),
      ),
  })

/**
 * A file with its content. Read once per opening: the editor holds the content from then
 * on, and a newer revision shows up as a conflict when saving.
 */
export const fileQuery = (ref: WorkspaceRef, path: string) =>
  queryOptions({
    queryKey: [...workspaceKey(ref), 'files', path],
    queryFn: () =>
      unwrap(
        api.GET(`${WORKSPACE}/files`, { params: { path: pathParams(ref), query: { path } } }),
      ),
    staleTime: Infinity,
    gcTime: 0,
  })

/** Refreshes every folder listing of the workspace. */
function useRefreshFolders(ref: WorkspaceRef) {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: [...workspaceKey(ref), 'folders'] })
}

export function createWorkspaceFile(ref: WorkspaceRef, path: string, content = ''): Promise<WorkspaceFile> {
  return unwrap(
    api.POST(`${WORKSPACE}/files`, { params: { path: pathParams(ref) }, body: { path, content } }),
  )
}

export function useCreateFile(ref: WorkspaceRef) {
  const refresh = useRefreshFolders(ref)
  return useMutation({
    // Empty content by default: every file type starts from it, a notebook as one without cells.
    mutationFn: ({ path, content = '' }: { path: string; content?: string }) =>
      createWorkspaceFile(ref, path, content),
    onSuccess: refresh,
  })
}

export { useRefreshFolders }

/** Saves the content over the revision it was edited from; a newer one is a 409. */
export function useSaveFile(ref: WorkspaceRef) {
  const refresh = useRefreshFolders(ref)
  return useMutation({
    mutationFn: ({ path, content, revision }: { path: string; content: string; revision: number }) =>
      unwrap(
        api.PUT(`${WORKSPACE}/files`, {
          params: { path: pathParams(ref), query: { path } },
          body: { content, revision },
        }),
      ),
    onSuccess: refresh,
  })
}

/** Reads the file again, past what the editor opened. */
export function useReloadFile(ref: WorkspaceRef) {
  const queryClient = useQueryClient()
  return (path: string): Promise<WorkspaceFile> =>
    queryClient.fetchQuery({ ...fileQuery(ref, path), staleTime: 0 })
}

/** Renames or moves a file or a folder (`folder`), with all it holds. */
export function moveWorkspaceItem(
  ref: WorkspaceRef,
  path: string,
  to: string,
  folder: boolean,
) {
  return unwrap(
    api.POST(folder ? `${WORKSPACE}/folders/move` : `${WORKSPACE}/files/move`, {
      params: { path: pathParams(ref) },
      body: { path, to },
    }),
  )
}

/** Renames or moves a file or a folder (`folder`), with all it holds. */
export function useMove(ref: WorkspaceRef) {
  const refresh = useRefreshFolders(ref)
  return useMutation({
    mutationFn: ({ path, to, folder }: { path: string; to: string; folder: boolean }) =>
      moveWorkspaceItem(ref, path, to, folder),
    onSuccess: refresh,
  })
}

/** Deletes a file or a folder (`folder`) with every file in it. */
export function useDelete(ref: WorkspaceRef) {
  const refresh = useRefreshFolders(ref)
  return useMutation({
    mutationFn: ({ path, folder }: { path: string; folder: boolean }) =>
      folder
        ? unwrap(
            api.DELETE(`${WORKSPACE}/folders`, {
              params: { path: pathParams(ref), query: { path } },
            }),
          )
        : unwrap(
            api.DELETE(`${WORKSPACE}/files`, {
              params: { path: pathParams(ref), query: { path } },
            }),
          ),
    onSuccess: refresh,
  })
}
