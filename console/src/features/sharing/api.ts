import {
  queryOptions,
  useMutation,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query'
import {
  api,
  ApiError,
  errorMessage,
  logIn,
  unwrap,
  type Collection,
  type CollectionCreate,
  type CollectionUpdate,
  type ConsumerAdd,
  type Endpoint,
  type EndpointCreate,
  type EndpointResult,
  type EndpointUpdate,
  type QueryResult,
} from '@/api/client'
import { tableOf } from '@/features/sharing/endpoints'

// --- Query endpoints -----------------------------------------------------------------

export const endpointsQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'endpoints'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/endpoints', {
          params: { path: { project_id: project } },
        }),
      ),
  })

export const endpointQuery = (project: string, id: string) =>
  queryOptions({
    queryKey: ['projects', project, 'endpoints', id],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/endpoints/{endpoint_id}', {
          params: { path: { project_id: project, endpoint_id: id } },
        }),
      ),
  })

/** Reads the list again, and what the collections hold. */
function endpointsChanged(queryClient: QueryClient, project: string) {
  return Promise.all([
    queryClient.invalidateQueries({ queryKey: endpointsQuery(project).queryKey, exact: true }),
    queryClient.invalidateQueries({ queryKey: collectionsQuery(project).queryKey }),
  ])
}

function savedEndpoint(queryClient: QueryClient, project: string, endpoint: Endpoint) {
  queryClient.setQueryData(endpointQuery(project, endpoint.id).queryKey, endpoint)
  return endpointsChanged(queryClient, project)
}

export function useCreateEndpoint(project: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: EndpointCreate) =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/endpoints', {
          params: { path: { project_id: project } },
          body,
        }),
      ),
    onSuccess: (endpoint) => savedEndpoint(queryClient, project, endpoint),
  })
}

export function useUpdateEndpoint(project: string, id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: EndpointUpdate) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_id}/endpoints/{endpoint_id}', {
          params: { path: { project_id: project, endpoint_id: id } },
          body,
        }),
      ),
    onSuccess: (endpoint) => savedEndpoint(queryClient, project, endpoint),
  })
}

/** For DisplayNameForm: an update of the display name alone. */
export function useRenameEndpoint(project: string, id: string) {
  const update = useUpdateEndpoint(project, id)
  return useMutation({
    mutationFn: (displayName: string) => update.mutateAsync({ display_name: displayName }),
  })
}

export function useDeleteEndpoint(project: string, id: string) {
  const queryClient = useQueryClient()
  // Takes the typed name, as DeleteForm passes it, but the API asks for no confirmation.
  return useMutation<void, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_id}/endpoints/{endpoint_id}', {
          params: { path: { project_id: project, endpoint_id: id } },
        }),
      ),
    onSuccess: () => {
      queryClient.setQueryData(endpointsQuery(project).queryKey, (endpoints) =>
        endpoints?.filter((endpoint) => endpoint.id !== id),
      )
      return endpointsChanged(queryClient, project)
    },
  })
}

// --- Collections ---------------------------------------------------------------------

export const collectionsQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'collections'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/collections', {
          params: { path: { project_id: project } },
        }),
      ),
  })

export const collectionQuery = (project: string, collection: string) =>
  queryOptions({
    queryKey: ['projects', project, 'collections', collection],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/collections/{collection_id}', {
          params: { path: { project_id: project, collection_id: collection } },
        }),
      ),
  })

/** Every protocol a collection may enable. */
export const protocolsQuery = queryOptions({
  queryKey: ['sharing-protocols'],
  queryFn: () => unwrap(api.GET('/api/v1/sharing-protocols')),
  // They change only with a new control plane.
  staleTime: Infinity,
})

/** The collections of any project given to the logged-in user, as a consumer. */
export const sharedWithMeQuery = () =>
  queryOptions({
    queryKey: ['collections', 'shared'],
    queryFn: () => unwrap(api.GET('/api/v1/collections')),
  })

/** Reads the list again, and the endpoints, which name the collections that hold them. */
function collectionsChanged(queryClient: QueryClient, project: string) {
  return Promise.all([
    queryClient.invalidateQueries({ queryKey: collectionsQuery(project).queryKey, exact: true }),
    queryClient.invalidateQueries({ queryKey: endpointsQuery(project).queryKey }),
  ])
}

function savedCollection(queryClient: QueryClient, project: string, collection: Collection) {
  queryClient.setQueryData(collectionQuery(project, collection.id).queryKey, collection)
  return collectionsChanged(queryClient, project)
}

export function useCreateCollection(project: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: CollectionCreate) =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/collections', {
          params: { path: { project_id: project } },
          body,
        }),
      ),
    onSuccess: (collection) => savedCollection(queryClient, project, collection),
  })
}

export function useUpdateCollection(project: string, collection: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: CollectionUpdate) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_id}/collections/{collection_id}', {
          params: { path: { project_id: project, collection_id: collection } },
          body,
        }),
      ),
    onSuccess: (saved) => savedCollection(queryClient, project, saved),
  })
}

/** For DisplayNameForm: an update of the display name alone. */
export function useRenameCollection(project: string, collection: string) {
  const update = useUpdateCollection(project, collection)
  return useMutation({
    mutationFn: (displayName: string) => update.mutateAsync({ display_name: displayName }),
  })
}

export function useDeleteCollection(project: string, collection: string) {
  const queryClient = useQueryClient()
  // Takes the typed name, as DeleteForm passes it, but the API asks for no confirmation.
  return useMutation<void, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_id}/collections/{collection_id}', {
          params: { path: { project_id: project, collection_id: collection } },
        }),
      ),
    onSuccess: () => {
      queryClient.setQueryData(collectionsQuery(project).queryKey, (collections) =>
        collections?.filter((c) => c.id !== collection),
      )
      return collectionsChanged(queryClient, project)
    },
  })
}

/** The query endpoints in the collection. */
export const collectionEndpointsQuery = (project: string, collection: string) =>
  queryOptions({
    queryKey: ['projects', project, 'collections', collection, 'endpoints'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/collections/{collection_id}/endpoints', {
          params: { path: { project_id: project, collection_id: collection } },
        }),
      ),
  })

function heldChanged(queryClient: QueryClient, project: string, collection: string) {
  return Promise.all([
    queryClient.invalidateQueries({
      queryKey: collectionEndpointsQuery(project, collection).queryKey,
    }),
    queryClient.invalidateQueries({ queryKey: endpointsQuery(project).queryKey }),
  ])
}

export function useAddToCollection(project: string, collection: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (endpoints: string[]) =>
      Promise.all(
        endpoints.map((endpoint) =>
          unwrap(
            api.PUT(
              '/api/v1/projects/{project_id}/collections/{collection_id}/endpoints/{endpoint_id}',
              {
                params: {
                  path: { project_id: project, collection_id: collection, endpoint_id: endpoint },
                },
              },
            ),
          ),
        ),
      ),
    // Also after an error: some may be in it by then.
    onSettled: () => heldChanged(queryClient, project, collection),
  })
}

export function useRemoveFromCollection(project: string, collection: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (endpoint: string) =>
      unwrap(
        api.DELETE(
          '/api/v1/projects/{project_id}/collections/{collection_id}/endpoints/{endpoint_id}',
          {
            params: {
              path: { project_id: project, collection_id: collection, endpoint_id: endpoint },
            },
          },
        ),
      ),
    onSuccess: () => heldChanged(queryClient, project, collection),
  })
}

// --- Consumers -----------------------------------------------------------------------

/** Who may read the collection besides the project's members. */
export const consumersQuery = (project: string, collection: string) =>
  queryOptions({
    queryKey: ['projects', project, 'collections', collection, 'consumers'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/collections/{collection_id}/consumers', {
          params: { path: { project_id: project, collection_id: collection } },
        }),
      ),
  })

export function useAddConsumer(project: string, collection: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ConsumerAdd) =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/collections/{collection_id}/consumers', {
          params: { path: { project_id: project, collection_id: collection } },
          body,
        }),
      ),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: consumersQuery(project, collection).queryKey }),
  })
}

export function useRemoveConsumer(project: string, collection: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (userId: string) =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_id}/collections/{collection_id}/consumers/{user_id}', {
          params: { path: { project_id: project, collection_id: collection, user_id: userId } },
        }),
      ),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: consumersQuery(project, collection).queryKey }),
  })
}

// --- Calling an endpoint over HTTP ---------------------------------------------------

/** Where an endpoint is: its project and id. */
export type EndpointPlace = { project: string; id: string }

/** How a call is made: values for the parameters, as text, and how to answer. */
export type EndpointCall = {
  values: Record<string, string>
  format?: 'json' | 'csv'
  limit?: number
}

/**
 * The URL of a call over HTTP, from this origin. A parameter left empty is left out, so
 * the endpoint uses its default.
 */
export function endpointDataUrl(place: EndpointPlace, call: EndpointCall): string {
  const query = new URLSearchParams()
  for (const [name, value] of Object.entries(call.values)) {
    if (value !== '') {
      query.append(name, value)
    }
  }
  if (call.limit !== undefined) {
    query.append('limit', String(call.limit))
  }
  if (call.format === 'csv') {
    query.append('format', 'csv')
  }
  const path = [
    '/api/v1/projects',
    encodeURIComponent(place.project),
    'endpoints',
    encodeURIComponent(place.id),
    'data',
  ].join('/')
  const search = query.toString()
  return search ? `${path}?${search}` : path
}

/**
 * Calls an endpoint, as its consumers do. With fetch, not the typed client: the query
 * string holds the endpoint's own parameters, which the API schema cannot name. Gives the
 * rows as a table shows them.
 */
export function useCallEndpoint(place: EndpointPlace) {
  return useMutation({
    mutationFn: async (call: EndpointCall): Promise<QueryResult> => {
      const response = await fetch(endpointDataUrl(place, { ...call, format: 'json' }))
      if (response.status === 401) {
        logIn()
      }
      const body: unknown = await response.json().catch(() => undefined)
      if (!response.ok) {
        throw new ApiError(response.status, errorMessage(body, response))
      }
      return tableOf(body as EndpointResult)
    },
  })
}
