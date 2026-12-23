import {
  infiniteQueryOptions,
  type QueryClient,
  queryOptions,
  useMutation,
  useQueryClient,
} from '@tanstack/react-query'
import {
  api,
  ApiError,
  type Catalog,
  type CatalogCreate,
  type CatalogUpdate,
  errorMessage,
  logIn,
  unwrap,
  type Upload,
} from '@/api/client'
import { grantsQuery } from '@/features/grants/api'

// Keys sit under the project's own key, ['projects', project], so they read as its children.
export const catalogsQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'catalogs'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/catalogs', {
          params: { path: { project_id: project } },
        }),
      ),
  })

export const catalogQuery = (project: string, name: string) =>
  queryOptions({
    queryKey: ['projects', project, 'catalogs', name],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/catalogs/{catalog_name}', {
          params: { path: { project_id: project, catalog_name: name } },
        }),
      ),
  })

/** Puts the catalog the API returned into the cache and refreshes the project's list. */
function saved(queryClient: QueryClient, project: string, catalog: Catalog) {
  queryClient.setQueryData(catalogQuery(project, catalog.sql_name).queryKey, catalog)
  return queryClient.invalidateQueries({ queryKey: catalogsQuery(project).queryKey, exact: true })
}

export function useCreateCatalog(project: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: CatalogCreate) =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/catalogs', {
          params: { path: { project_id: project } },
          body,
        }),
      ),
    onSuccess: (catalog) => {
      // It may come with a grant for all people.
      void queryClient.invalidateQueries({ queryKey: grantsQuery(project).queryKey })
      return saved(queryClient, project, catalog)
    },
  })
}

export function useUpdateCatalog(project: string, name: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: CatalogUpdate) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_id}/catalogs/{catalog_name}', {
          params: { path: { project_id: project, catalog_name: name } },
          body,
        }),
      ),
    onSuccess: (catalog) => saved(queryClient, project, catalog),
  })
}

export function useRetryCatalog(project: string, name: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/catalogs/{catalog_name}/retry', {
          params: { path: { project_id: project, catalog_name: name } },
        }),
      ),
    onSuccess: (catalog) => saved(queryClient, project, catalog),
  })
}

export function useDeleteCatalog(project: string, name: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (confirmName: string) =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_id}/catalogs/{catalog_name}', {
          params: { path: { project_id: project, catalog_name: name }, query: { confirm_sql_name: confirmName } },
        }),
      ),
    onSuccess: () => {
      // As with projects: the catalog's own entry is left for garbage collection, so the
      // still-mounted catalog page does not fetch it again and get a 404.
      queryClient.setQueryData(catalogsQuery(project).queryKey, (catalogs) =>
        catalogs?.filter((catalog) => catalog.sql_name !== name),
      )
      // Its grants went with it.
      void queryClient.invalidateQueries({ queryKey: grantsQuery(project).queryKey })
      return queryClient.invalidateQueries({
        queryKey: catalogsQuery(project).queryKey,
        exact: true,
      })
    },
  })
}

// What a catalog holds lives on the catalog server, so it is read when shown, not kept long.
// A namespace is a list of levels: ['sales', 'bronze'] is sales.bronze in SQL.

export const namespacesQuery = (project: string, catalog: string, parent: string[]) =>
  queryOptions({
    queryKey: ['projects', project, 'catalogs', catalog, 'namespaces', parent],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/catalogs/{catalog_name}/namespaces', {
          params: { path: { project_id: project, catalog_name: catalog }, query: { parent } },
        }),
      ),
  })

/** Creates a namespace, by its levels; all but the last must exist. */
export function useCreateNamespace(project: string, catalog: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (namespace: string[]) =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/catalogs/{catalog_name}/namespaces', {
          params: { path: { project_id: project, catalog_name: catalog } },
          body: { namespace },
        }),
      ),
    onSuccess: (namespace) => {
      // Grants may have waited for it.
      void queryClient.invalidateQueries({ queryKey: grantsQuery(project).queryKey })
      return queryClient.invalidateQueries({
        queryKey: namespacesQuery(project, catalog, namespace.slice(0, -1)).queryKey,
      })
    },
  })
}

/** Drops an empty namespace: one with no tables, namespaces or volumes left. */
export function useDeleteNamespace(project: string, catalog: string, namespace: string[]) {
  const queryClient = useQueryClient()
  // Takes the name typed to confirm, as other deletes do; the API needs none, so it is not sent.
  return useMutation<void, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_id}/catalogs/{catalog_name}/namespaces', {
          params: { path: { project_id: project, catalog_name: catalog }, query: { namespace } },
        }),
      ),
    onSuccess: () => {
      // Its grants went with it.
      void queryClient.invalidateQueries({ queryKey: grantsQuery(project).queryKey })
      return queryClient.invalidateQueries({
        queryKey: namespacesQuery(project, catalog, namespace.slice(0, -1)).queryKey,
        exact: true,
      })
    },
  })
}

export const tablesQuery = (project: string, catalog: string, namespace: string[]) =>
  queryOptions({
    queryKey: ['projects', project, 'catalogs', catalog, 'tables', namespace],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/catalogs/{catalog_name}/tables', {
          params: { path: { project_id: project, catalog_name: catalog }, query: { namespace } },
        }),
      ),
  })

export const tableQuery = (project: string, catalog: string, namespace: string[], table: string) =>
  queryOptions({
    queryKey: ['projects', project, 'catalogs', catalog, 'tables', namespace, table],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/catalogs/{catalog_name}/tables/{table}', {
          params: {
            path: { project_id: project, catalog_name: catalog, table },
            query: { namespace },
          },
        }),
      ),
  })

// Rows shown on a table's Sample data tab.
const SAMPLE_ROWS = 100

/**
 * The table's first rows, read with a query. Each read starts Spark work, so it is kept for the
 * session: opening the tab again shows the same rows until the page reloads or Refresh is used.
 */
export const sampleQuery = (project: string, catalog: string, namespace: string[], table: string, sql: string) =>
  queryOptions({
    queryKey: [...tableQuery(project, catalog, namespace, table).queryKey, 'sample'],
    queryFn: () =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/query', {
          params: { path: { project_id: project } },
          body: { sql, max_rows: SAMPLE_ROWS },
        }),
      ),
    staleTime: Infinity,
    retry: false,
  })

// A volume is addressed as catalog.namespace.volume; a path in it is relative, and a
// folder's path ends with "/" ("" is the volume itself).
export type VolumeRef = { project: string; catalog: string; namespace: string; volume: string }

const VOLUMES = '/api/v1/projects/{project_id}/catalogs/{catalog_name}/volumes'
const VOLUME = `${VOLUMES}/{namespace}/{name}` as const

const pathParams = (ref: VolumeRef) => ({
  project_id: ref.project,
  catalog_name: ref.catalog,
  namespace: ref.namespace,
  name: ref.volume,
})

// The control plane's URL of the volume, for what openapi-fetch does not cover: a part's
// raw bytes with upload progress, and links that download a file.
function volumeUrl(ref: VolumeRef): string {
  const parts = [ref.project, ref.catalog, ref.namespace, ref.volume].map(encodeURIComponent)
  return `/api/v1/projects/${parts[0]}/catalogs/${parts[1]}/volumes/${parts[2]}/${parts[3]}`
}

export const volumesQuery = (project: string, catalog: string) =>
  queryOptions({
    queryKey: ['projects', project, 'catalogs', catalog, 'volumes'],
    queryFn: () =>
      unwrap(
        api.GET(VOLUMES, {
          params: { path: { project_id: project, catalog_name: catalog } },
        }),
      ),
  })

export const volumeQuery = (ref: VolumeRef) =>
  queryOptions({
    queryKey: [...volumesQuery(ref.project, ref.catalog).queryKey, ref.namespace, ref.volume],
    queryFn: () => unwrap(api.GET(VOLUME, { params: { path: pathParams(ref) } })),
  })

// Entries per page of a folder.
const PAGE = 200

/** One level of a folder, read live from storage in pages. */
export const folderQuery = (ref: VolumeRef, folder: string) =>
  infiniteQueryOptions({
    queryKey: [...volumeQuery(ref).queryKey, 'folders', folder],
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET(`${VOLUME}/folders`, {
          params: {
            path: pathParams(ref),
            query: { path: folder, limit: PAGE, cursor: pageParam ?? undefined },
          },
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.cursor,
  })

/** Refreshes every listing of the volume's folders. */
function invalidateFolders(queryClient: ReturnType<typeof useQueryClient>, ref: VolumeRef) {
  return queryClient.invalidateQueries({ queryKey: [...volumeQuery(ref).queryKey, 'folders'] })
}

export function useCreateVolume(project: string, catalog: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { namespace: string; name: string }) =>
      unwrap(
        api.POST(VOLUMES, {
          params: { path: { project_id: project, catalog_name: catalog } },
          body,
        }),
      ),
    onSuccess: () => {
      // Grants may have waited for its namespace.
      void queryClient.invalidateQueries({ queryKey: grantsQuery(project).queryKey })
      return queryClient.invalidateQueries({ queryKey: volumesQuery(project, catalog).queryKey })
    },
  })
}

export function useRenameVolume(ref: VolumeRef) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (name: string) =>
      unwrap(api.PATCH(VOLUME, { params: { path: pathParams(ref) }, body: { name } })),
    onSuccess: () => {
      // Its grants go by its new name.
      void queryClient.invalidateQueries({ queryKey: grantsQuery(ref.project).queryKey })
      return queryClient.invalidateQueries({
        queryKey: volumesQuery(ref.project, ref.catalog).queryKey,
        exact: true,
      })
    },
  })
}

export function useDeleteVolume(ref: VolumeRef) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (confirmName: string) =>
      unwrap(
        api.DELETE(VOLUME, {
          params: { path: pathParams(ref), query: { confirm_name: confirmName } },
        }),
      ),
    onSuccess: () => {
      // Its grants went with it.
      void queryClient.invalidateQueries({ queryKey: grantsQuery(ref.project).queryKey })
      // As with catalogs: the volume's own entry is left alone, so the page still showing
      // it does not fetch it again and get a 404.
      return queryClient.invalidateQueries({
        queryKey: volumesQuery(ref.project, ref.catalog).queryKey,
        exact: true,
      })
    },
  })
}

export function useDeleteFile(ref: VolumeRef) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (path: string) =>
      unwrap(
        api.DELETE(`${VOLUME}/files`, { params: { path: pathParams(ref), query: { path } } }),
      ),
    onSuccess: () => invalidateFolders(queryClient, ref),
  })
}

export function useDeleteFolder(ref: VolumeRef) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (path: string) =>
      unwrap(
        api.DELETE(`${VOLUME}/folders`, { params: { path: pathParams(ref), query: { path } } }),
      ),
    onSuccess: () => invalidateFolders(queryClient, ref),
  })
}

/** Refreshes the volume's folders once uploads land in them. */
export function useRefreshFolders(ref: VolumeRef) {
  const queryClient = useQueryClient()
  return () => invalidateFolders(queryClient, ref)
}

/** The file's content: downloaded, or shown for the few types the control plane allows. */
export function fileUrl(ref: VolumeRef, path: string): string {
  return `${volumeUrl(ref)}/files/content?${new URLSearchParams({ path })}`
}

// The types the control plane serves inline (volumes/router.py INLINE_TYPES); the
// console offers a preview only for these.
const PREVIEWS = ['.png', '.jpg', '.jpeg', '.webp', '.pdf']

export function canPreview(path: string): boolean {
  const name = path.toLowerCase()
  return PREVIEWS.some((extension) => name.endsWith(extension))
}

// Uploads

// Tries per part before the upload stops and waits for the user to resume it.
const ATTEMPTS = 3

export class UploadCanceled extends Error {
  constructor() {
    super('Canceled')
    this.name = 'UploadCanceled'
  }
}

/**
 * Uploads one file in parts. Starts the upload unless `uploadId` names one already open,
 * then sends the parts it has not received and completes it. `onProgress` gets the bytes
 * sent so far; `onStarted` the upload's id, to resume or cancel it later.
 */
export async function uploadFile({
  ref,
  path,
  file,
  uploadId,
  signal,
  onStarted,
  onProgress,
}: {
  ref: VolumeRef
  path: string
  file: File
  uploadId: string | null
  signal: AbortSignal
  onStarted: (uploadId: string) => void
  onProgress: (sent: number) => void
}): Promise<void> {
  const upload: Upload = uploadId
    ? await unwrap(
        api.GET(`${VOLUME}/uploads/{upload_id}`, {
          params: { path: { ...pathParams(ref), upload_id: uploadId } },
        }),
      )
    : await unwrap(
        api.POST(`${VOLUME}/uploads`, {
          params: { path: pathParams(ref) },
          body: { path, size: file.size },
        }),
      )
  onStarted(upload.id)

  const received = new Set(upload.received)
  const partBytes = (number: number) =>
    Math.min(upload.part_size, file.size - (number - 1) * upload.part_size)
  let done = [...received].reduce((sum, number) => sum + partBytes(number), 0)
  onProgress(done)

  for (let number = 1; number <= upload.parts; number++) {
    if (received.has(number)) {
      continue
    }
    const start = (number - 1) * upload.part_size
    const body = file.slice(start, start + partBytes(number))
    await withRetries(signal, () =>
      sendPart(ref, upload.id, number, body, signal, (sent) => onProgress(done + sent)),
    )
    done += body.size
    onProgress(done)
  }
  await unwrap(
    api.POST(`${VOLUME}/uploads/{upload_id}/complete`, {
      params: { path: { ...pathParams(ref), upload_id: upload.id } },
    }),
  )
}

/** Drops an open upload and the parts it received. */
export async function abortUpload(ref: VolumeRef, uploadId: string): Promise<void> {
  await unwrap(
    api.DELETE(`${VOLUME}/uploads/{upload_id}`, {
      params: { path: { ...pathParams(ref), upload_id: uploadId } },
    }),
  )
}

async function withRetries(signal: AbortSignal, send: () => Promise<void>): Promise<void> {
  for (let attempt = 1; ; attempt++) {
    try {
      return await send()
    } catch (error) {
      // A refused part (a 4xx) fails the same way again; the network or storage may not.
      const lasting = error instanceof ApiError && error.status < 500
      if (signal.aborted || lasting || attempt === ATTEMPTS) {
        throw error
      }
      await sleep(1000 * 2 ** (attempt - 1), signal)
    }
  }
}

/** XMLHttpRequest, not fetch: only it reports how much of a request body has been sent. */
function sendPart(
  ref: VolumeRef,
  uploadId: string,
  number: number,
  body: Blob,
  signal: AbortSignal,
  onProgress: (sent: number) => void,
): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new UploadCanceled())
      return
    }
    const request = new XMLHttpRequest()
    const url = `${volumeUrl(ref)}/uploads/${encodeURIComponent(uploadId)}/parts/${number}`
    const cancel = () => request.abort()
    signal.addEventListener('abort', cancel, { once: true })
    request.open('PUT', url)
    request.upload.onprogress = (event) => onProgress(event.loaded)
    request.onload = () => {
      signal.removeEventListener('abort', cancel)
      if (request.status === 204) {
        resolve()
        return
      }
      if (request.status === 401) {
        logIn()
      }
      let detail: unknown
      try {
        detail = JSON.parse(request.responseText)
      } catch {
        detail = undefined
      }
      const response = new Response(null, { status: request.status, statusText: request.statusText })
      reject(new ApiError(request.status, errorMessage(detail, response)))
    }
    request.onerror = () => {
      signal.removeEventListener('abort', cancel)
      reject(new Error('The connection broke while sending a part'))
    }
    request.onabort = () => reject(new UploadCanceled())
    request.send(body)
  })
}

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(resolve, ms)
    signal.addEventListener(
      'abort',
      () => {
        clearTimeout(timer)
        reject(new UploadCanceled())
      },
      { once: true },
    )
  })
}
