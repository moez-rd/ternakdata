import { queryOptions, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  api,
  unwrap,
  type FileType,
  type WorkspaceCreate,
  type WorkspaceFile,
} from '@/api/client'

// A workspace is addressed by its id; a path in it is relative, and a folder's path ends
// with "/" ("" is the workspace itself).
export type WorkspaceRef = { project: string; id: string }

const WORKSPACES = '/api/v1/projects/{project_id}/workspaces'
const WORKSPACE = `${WORKSPACES}/{workspace_id}` as const

const pathParams = (ref: WorkspaceRef) => ({ project_id: ref.project, workspace_id: ref.id })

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
    queryFn: () => unwrap(api.GET(WORKSPACES, { params: { path: { project_id: project } } })),
  })

const workspaceKey = (ref: WorkspaceRef) => [...workspacesQuery(ref.project).queryKey, ref.id]

/** One workspace, with how many files it holds now. */
export const workspaceQuery = (ref: WorkspaceRef) =>
  queryOptions({
    queryKey: workspaceKey(ref),
    queryFn: () => unwrap(api.GET(WORKSPACE, { params: { path: pathParams(ref) } })),
    staleTime: 0,
  })

/** The name of one of the project's shared workspaces; undefined until it is read. */
export function useWorkspaceName({ project, id }: WorkspaceRef): string | undefined {
  const { data } = useQuery(workspacesQuery(project))
  return data?.find((workspace) => workspace.id === id)?.display_name
}

/** Reads the list again, and not every folder below its key. */
function useRefreshWorkspaces(project: string) {
  const queryClient = useQueryClient()
  return () =>
    queryClient.invalidateQueries({ queryKey: workspacesQuery(project).queryKey, exact: true })
}

export function useCreateWorkspace(project: string) {
  const refresh = useRefreshWorkspaces(project)
  return useMutation({
    mutationFn: (body: WorkspaceCreate) =>
      unwrap(api.POST(WORKSPACES, { params: { path: { project_id: project } }, body })),
    onSuccess: refresh,
  })
}

export function useRenameWorkspace(ref: WorkspaceRef) {
  const queryClient = useQueryClient()
  const refresh = useRefreshWorkspaces(ref.project)
  return useMutation({
    mutationFn: (display_name: string) =>
      unwrap(api.PATCH(WORKSPACE, { params: { path: pathParams(ref) }, body: { display_name } })),
    onSuccess: () =>
      Promise.all([
        refresh(),
        // They say where their code is by the workspace's name.
        queryClient.invalidateQueries({ queryKey: ['projects', ref.project, 'transformations'] }),
      ]),
  })
}

/**
 * Deletes a workspace with its files. `leave` closes a file of it that is open, before the
 * workspace goes from the list.
 */
export function useDeleteWorkspace(ref: WorkspaceRef, leave: () => Promise<void>) {
  const queryClient = useQueryClient()
  const refresh = useRefreshWorkspaces(ref.project)
  return useMutation<unknown, Error, string>({
    mutationFn: () => unwrap(api.DELETE(WORKSPACE, { params: { path: pathParams(ref) } })),
    onSuccess: async () => {
      await leave()
      await refresh()
      queryClient.removeQueries({ queryKey: workspaceKey(ref) })
    },
  })
}

export const workspaceFoldersKey = (ref: WorkspaceRef) =>
  [...workspaceKey(ref), 'folders'] as const

/** One level of a folder: its folders, then its files. */
export const folderQuery = (ref: WorkspaceRef, folder: string) =>
  queryOptions({
    queryKey: [...workspaceFoldersKey(ref), folder],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET(`${WORKSPACE}/folders`, {
          params: { path: pathParams(ref), query: { path: folder } },
          signal,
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
  return () => queryClient.invalidateQueries({ queryKey: workspaceFoldersKey(ref) })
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
  const queryClient = useQueryClient()
  const refreshFolders = useRefreshFolders(ref)
  return useMutation({
    mutationFn: ({ path, content, revision }: { path: string; content: string; revision: number }) =>
      unwrap(
        api.PUT(`${WORKSPACE}/files`, {
          params: { path: pathParams(ref), query: { path } },
          body: { content, revision },
        }),
      ),
    onSuccess: () =>
      Promise.all([
        refreshFolders(),
        // What a target would publish may differ now: see changesQuery.
        queryClient.invalidateQueries({
          predicate: ({ queryKey }) =>
            queryKey[0] === 'projects' && queryKey[1] === ref.project && queryKey[4] === 'changes',
        }),
      ]),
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

/** Deletes a file or a folder (`folder`) with every file in it. */
export function deleteWorkspaceItem(ref: WorkspaceRef, path: string, folder: boolean) {
  return folder
    ? unwrap(
        api.DELETE(`${WORKSPACE}/folders`, {
          params: { path: pathParams(ref), query: { path } },
        }),
      )
    : unwrap(
        api.DELETE(`${WORKSPACE}/files`, {
          params: { path: pathParams(ref), query: { path } },
        }),
      )
}
