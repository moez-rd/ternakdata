import {
  queryOptions,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query'
import {
  api,
  unwrap,
  type Connection,
  type ConnectionCreate,
  type ConnectionUpdate,
  type PostgresSettings,
} from './client'

/** A new connection's settings, with the API's defaults. */
export const EMPTY_SETTINGS: PostgresSettings = {
  host: '',
  port: 5432,
  database: '',
  user: '',
  sslmode: 'prefer',
}

export const connectionsQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'connections'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/connections', {
          params: { path: { project_slug: project } },
        }),
      ),
  })

export const connectionQuery = (project: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'connections', slug],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/connections/{slug}', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
  })

/**
 * The tables in a schema of the connection's database, read live from it. Only owners may
 * (it uses the connection's password), so this runs when `enabled`, not in a loader.
 */
export function useSourceTables(project: string, slug: string, schema: string, enabled: boolean) {
  return useQuery({
    queryKey: ['projects', project, 'connections', slug, 'tables', schema],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/connections/{slug}/tables', {
          params: { path: { project_slug: project, slug }, query: { schema } },
        }),
      ),
    enabled,
    // The source database changes on its own: read it again when asked, not from cache.
    staleTime: 0,
    retry: false,
  })
}

function saved(queryClient: QueryClient, project: string, connection: Connection) {
  queryClient.setQueryData(connectionQuery(project, connection.slug).queryKey, connection)
  return queryClient.invalidateQueries({
    queryKey: connectionsQuery(project).queryKey,
    exact: true,
  })
}

export function useCreateConnection(project: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ConnectionCreate) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/connections', {
          params: { path: { project_slug: project } },
          body,
        }),
      ),
    onSuccess: (connection) => saved(queryClient, project, connection),
  })
}

export function useUpdateConnection(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ConnectionUpdate) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_slug}/connections/{slug}', {
          params: { path: { project_slug: project, slug } },
          body,
        }),
      ),
    onSuccess: (connection) => saved(queryClient, project, connection),
  })
}

/** For DisplayNameForm: an update of the display name alone. */
export function useRenameConnection(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (displayName: string) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_slug}/connections/{slug}', {
          params: { path: { project_slug: project, slug } },
          body: { display_name: displayName },
        }),
      ),
    onSuccess: (connection) => saved(queryClient, project, connection),
  })
}

export function useTestConnection(project: string, slug: string) {
  return useMutation({
    mutationFn: () =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/connections/{slug}/test', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
  })
}

export function useDeleteConnection(project: string, slug: string) {
  const queryClient = useQueryClient()
  // Takes the typed slug, as DeleteForm passes it, but the API asks for no confirmation.
  return useMutation<void, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_slug}/connections/{slug}', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
    onSuccess: () => {
      queryClient.setQueryData(connectionsQuery(project).queryKey, (connections) =>
        connections?.filter((connection) => connection.slug !== slug),
      )
      return queryClient.invalidateQueries({
        queryKey: connectionsQuery(project).queryKey,
        exact: true,
      })
    },
  })
}
