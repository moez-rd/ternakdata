import {
  type QueryClient,
  queryOptions,
  useMutation,
  useQuery,
  useQueryClient,
  useSuspenseQuery,
} from '@tanstack/react-query'
import {
  api,
  type Capability,
  type Connection,
  type ConnectionCreate,
  type ConnectionUpdate,
  type Connector,
  type SourceConnector,
  type SampleRequest,
  unwrap,
  type VolumeSourceRead,
} from '@/api/client'

export const connectionsQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'connections'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/connections', {
          params: { path: { project_id: project } },
        }),
      ),
  })

export const connectionQuery = (project: string, id: string) =>
  queryOptions({
    queryKey: ['projects', project, 'connections', id],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/connections/{connection_id}', {
          params: { path: { project_id: project, connection_id: id } },
        }),
      ),
  })

/**
 * The tables the connection may read, within `scope` (such as a schema), read live from the
 * system. Only owners may (it uses the connection's secret), so this runs when `enabled`, not
 * in a loader.
 */
export function useSourceObjects(
  project: string,
  id: string,
  scope: string | undefined,
  enabled: boolean,
) {
  return useQuery({
    queryKey: ['projects', project, 'connections', id, 'objects', scope],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/connections/{connection_id}/objects', {
          params: { path: { project_id: project, connection_id: id }, query: { scope } },
        }),
      ),
    enabled,
    // The source database changes on its own: read it again when asked, not from cache.
    staleTime: 0,
    retry: false,
  })
}

function saved(queryClient: QueryClient, project: string, connection: Connection) {
  queryClient.setQueryData(connectionQuery(project, connection.id).queryKey, connection)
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
        api.POST('/api/v1/projects/{project_id}/connections', {
          params: { path: { project_id: project } },
          body,
        }),
      ),
    onSuccess: (connection) => saved(queryClient, project, connection),
  })
}

export function useUpdateConnection(project: string, id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ConnectionUpdate) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_id}/connections/{connection_id}', {
          params: { path: { project_id: project, connection_id: id } },
          body,
        }),
      ),
    onSuccess: (connection) => saved(queryClient, project, connection),
  })
}

/** For DisplayNameForm: an update of the display name alone. */
export function useRenameConnection(project: string, id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (displayName: string) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_id}/connections/{connection_id}', {
          params: { path: { project_id: project, connection_id: id } },
          body: { display_name: displayName },
        }),
      ),
    onSuccess: (connection) => saved(queryClient, project, connection),
  })
}

export function useTestConnection(project: string, id: string) {
  return useMutation({
    mutationFn: () =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/connections/{connection_id}/test', {
          params: { path: { project_id: project, connection_id: id } },
        }),
      ),
  })
}

/**
 * The first page of an item, as an ingestion would read it. Nothing is saved. A child item,
 * such as a REST API resource under another, is tried with the first row of its parent.
 */
export function useSampleItem(project: string, id: string) {
  return useMutation({
    mutationFn: (body: SampleRequest) =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/connections/{connection_id}/sample', {
          params: { path: { project_id: project, connection_id: id } },
          body,
        }),
      ),
  })
}

export function useDeleteConnection(project: string, id: string) {
  const queryClient = useQueryClient()
  // Takes the typed name, as DeleteForm passes it, but the API asks for no confirmation.
  return useMutation<void, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_id}/connections/{connection_id}', {
          params: { path: { project_id: project, connection_id: id } },
        }),
      ),
    onSuccess: () => {
      queryClient.setQueryData(connectionsQuery(project).queryKey, (connections) =>
        connections?.filter((connection) => connection.id !== id),
      )
      return queryClient.invalidateQueries({
        queryKey: connectionsQuery(project).queryKey,
        exact: true,
      })
    },
  })
}

/** Every kind of connection, with what it can do and the JSON Schemas of its forms. */
export const connectorsQuery = queryOptions({
  queryKey: ['connectors'],
  queryFn: () => unwrap(api.GET('/api/v1/connectors')),
  // They change only with a new control plane.
  staleTime: Infinity,
})

/** The kind of an ingestion's source that reads files of a volume, with no connection. */
export const VOLUME_SOURCE = 'volume'

/** The kind of an ingestion's source that its own Python code gives, from a published
 * workspace file. */
export const PYTHON_SOURCE = 'python'

/** What an ingestion of the volume source takes as its source. */
export const volumeSourceQuery = queryOptions({
  queryKey: ['volume-source'],
  queryFn: () => unwrap(api.GET('/api/v1/volume-source')),
  staleTime: Infinity,
})

/**
 * The volume source as a connector with no connection, so the forms and tables of sources
 * take it as they take a connector's.
 */
export function volumeConnector(read: VolumeSourceRead): SourceConnector {
  return {
    ...read,
    reads: 'rows',
    readable: true,
    secret: { label: '', description: '', always: false },
    settings_schema: {},
    source_scope: null,
  }
}

/** The connector of `kind`. Load connectorsQuery in the route's loader first. */
export function useConnector(kind: string): Connector {
  const { data: connectors } = useSuspenseQuery(connectorsQuery)
  const connector = connectors.find((c) => c.kind === kind)
  if (!connector) {
    throw new Error(`The control plane has no connector of kind ${kind}`)
  }
  return connector
}

/** Whether ingestions read through the connector: it has a source. */
export function readsSource(connector: Connector): connector is SourceConnector {
  return connector.readable
}

/** The connector that reads an ingestion's source of `kind`, or the volume source's. Not for
 * the python kind, whose code reads it. Load connectorsQuery and volumeSourceQuery in the
 * route's loader first. */
export function useSourceConnector(kind: string): SourceConnector {
  const { data: connectors } = useSuspenseQuery(connectorsQuery)
  const { data: volumeSource } = useSuspenseQuery(volumeSourceQuery)
  if (kind === VOLUME_SOURCE) {
    return volumeConnector(volumeSource)
  }
  const connector = connectors.find((c) => c.kind === kind)
  if (!connector || !readsSource(connector)) {
    throw new Error(`The control plane has no connector of kind ${kind} that ingestions read`)
  }
  return connector
}

export function can(connector: Connector, capability: Capability): boolean {
  return connector.capabilities.includes(capability)
}
