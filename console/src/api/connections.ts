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
  type ConnectionKind,
  type ConnectionUpdate,
  type PostgresSettings,
  type RestApiSettings,
  type RestAuth,
  type RestResource,
} from '@/api/client'

/** A new PostgreSQL connection's settings, with the API's defaults. */
export const EMPTY_SETTINGS: PostgresSettings = {
  host: '',
  port: 5432,
  database: '',
  user: '',
  sslmode: 'prefer',
}

/** A new REST API connection's settings. */
export const EMPTY_REST_API_SETTINGS: RestApiSettings = {
  base_url: '',
  auth: { type: 'none' },
  headers: {},
  check_path: null,
}

/** What a REST API connection's secret is, for each way to sign in. */
export const SECRET_LABELS: Record<RestAuth['type'], string> = {
  none: 'Secret',
  bearer: 'Token',
  api_key: 'API key',
  basic: 'Password',
  oauth2_client_credentials: 'Client secret',
}

/** What each kind of connection reads from, as people call it. */
export const KIND_LABELS: Record<ConnectionKind, string> = {
  postgres: 'PostgreSQL',
  rest_api: 'REST API',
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
 * (it uses the connection's secret), so this runs when `enabled`, not in a loader.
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

/**
 * The first page of a REST API resource, as an ingestion would read it. Nothing is saved. A
 * child resource is tried with the first row of its parent.
 */
export function useSampleResource(project: string, slug: string) {
  return useMutation({
    mutationFn: (body: { resource: RestResource; parent: RestResource | null }) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/connections/{slug}/sample', {
          params: { path: { project_slug: project, slug } },
          body,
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
