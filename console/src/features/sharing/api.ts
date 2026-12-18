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
  type ConsumerAdd,
  type Endpoint,
  type EndpointCreate,
  type EndpointUpdate,
  type QueryResult,
  type Share,
  type ShareCreate,
  type ShareUpdate,
} from '@/api/client'

// --- Shares --------------------------------------------------------------------------

export const sharesQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'shares'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/shares', {
          params: { path: { project_slug: project } },
        }),
      ),
  })

export const shareQuery = (project: string, share: string) =>
  queryOptions({
    queryKey: ['projects', project, 'shares', share],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/shares/{share_slug}', {
          params: { path: { project_slug: project, share_slug: share } },
        }),
      ),
  })

/** Every protocol a share may enable. */
export const protocolsQuery = queryOptions({
  queryKey: ['sharing-protocols'],
  queryFn: () => unwrap(api.GET('/api/v1/sharing-protocols')),
  // They change only with a new control plane.
  staleTime: Infinity,
})

/** The shares of any project given to the logged-in user, as a consumer. */
export const sharedWithMeQuery = () =>
  queryOptions({
    queryKey: ['shares', 'shared'],
    queryFn: () => unwrap(api.GET('/api/v1/shares')),
  })

function savedShare(queryClient: QueryClient, project: string, share: Share) {
  queryClient.setQueryData(shareQuery(project, share.slug).queryKey, share)
  return queryClient.invalidateQueries({ queryKey: sharesQuery(project).queryKey, exact: true })
}

export function useCreateShare(project: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ShareCreate) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/shares', {
          params: { path: { project_slug: project } },
          body,
        }),
      ),
    onSuccess: (share) => savedShare(queryClient, project, share),
  })
}

export function useUpdateShare(project: string, share: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ShareUpdate) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_slug}/shares/{share_slug}', {
          params: { path: { project_slug: project, share_slug: share } },
          body,
        }),
      ),
    onSuccess: (saved) => savedShare(queryClient, project, saved),
  })
}

/** For DisplayNameForm: an update of the display name alone. */
export function useRenameShare(project: string, share: string) {
  const update = useUpdateShare(project, share)
  return useMutation({
    mutationFn: (displayName: string) => update.mutateAsync({ display_name: displayName }),
  })
}

export function useDeleteShare(project: string, share: string) {
  const queryClient = useQueryClient()
  // Takes the typed slug, as DeleteForm passes it, but the API asks for no confirmation.
  return useMutation<void, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_slug}/shares/{share_slug}', {
          params: { path: { project_slug: project, share_slug: share } },
        }),
      ),
    onSuccess: () => {
      queryClient.setQueryData(sharesQuery(project).queryKey, (shares) =>
        shares?.filter((s) => s.slug !== share),
      )
      return queryClient.invalidateQueries({ queryKey: sharesQuery(project).queryKey, exact: true })
    },
  })
}

// --- Consumers -----------------------------------------------------------------------

/** Who may read the share besides the project's members. */
export const consumersQuery = (project: string, share: string) =>
  queryOptions({
    queryKey: ['projects', project, 'shares', share, 'consumers'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/shares/{share_slug}/consumers', {
          params: { path: { project_slug: project, share_slug: share } },
        }),
      ),
  })

export function useAddConsumer(project: string, share: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ConsumerAdd) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/shares/{share_slug}/consumers', {
          params: { path: { project_slug: project, share_slug: share } },
          body,
        }),
      ),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: consumersQuery(project, share).queryKey }),
  })
}

export function useRemoveConsumer(project: string, share: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (userId: string) =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_slug}/shares/{share_slug}/consumers/{user_id}', {
          params: { path: { project_slug: project, share_slug: share, user_id: userId } },
        }),
      ),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: consumersQuery(project, share).queryKey }),
  })
}

// --- Query endpoints -----------------------------------------------------------------

export const endpointsQuery = (project: string, share: string) =>
  queryOptions({
    queryKey: ['projects', project, 'shares', share, 'endpoints'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/shares/{share_slug}/endpoints', {
          params: { path: { project_slug: project, share_slug: share } },
        }),
      ),
  })

export const endpointQuery = (project: string, share: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'shares', share, 'endpoints', slug],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/shares/{share_slug}/endpoints/{slug}', {
          params: { path: { project_slug: project, share_slug: share, slug } },
        }),
      ),
  })

function savedEndpoint(
  queryClient: QueryClient,
  project: string,
  share: string,
  endpoint: Endpoint,
) {
  queryClient.setQueryData(endpointQuery(project, share, endpoint.slug).queryKey, endpoint)
  return queryClient.invalidateQueries({
    queryKey: endpointsQuery(project, share).queryKey,
    exact: true,
  })
}

export function useCreateEndpoint(project: string, share: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: EndpointCreate) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/shares/{share_slug}/endpoints', {
          params: { path: { project_slug: project, share_slug: share } },
          body,
        }),
      ),
    onSuccess: (endpoint) => savedEndpoint(queryClient, project, share, endpoint),
  })
}

export function useUpdateEndpoint(project: string, share: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: EndpointUpdate) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_slug}/shares/{share_slug}/endpoints/{slug}', {
          params: { path: { project_slug: project, share_slug: share, slug } },
          body,
        }),
      ),
    onSuccess: (endpoint) => savedEndpoint(queryClient, project, share, endpoint),
  })
}

/** For DisplayNameForm: an update of the display name alone. */
export function useRenameEndpoint(project: string, share: string, slug: string) {
  const update = useUpdateEndpoint(project, share, slug)
  return useMutation({
    mutationFn: (displayName: string) => update.mutateAsync({ display_name: displayName }),
  })
}

export function useDeleteEndpoint(project: string, share: string, slug: string) {
  const queryClient = useQueryClient()
  // Takes the typed slug, as DeleteForm passes it, but the API asks for no confirmation.
  return useMutation<void, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_slug}/shares/{share_slug}/endpoints/{slug}', {
          params: { path: { project_slug: project, share_slug: share, slug } },
        }),
      ),
    onSuccess: () => {
      queryClient.setQueryData(endpointsQuery(project, share).queryKey, (endpoints) =>
        endpoints?.filter((endpoint) => endpoint.slug !== slug),
      )
      return queryClient.invalidateQueries({
        queryKey: endpointsQuery(project, share).queryKey,
        exact: true,
      })
    },
  })
}

// --- Calling an endpoint over HTTP ---------------------------------------------------

/** Where an endpoint is: its project, share and slug. */
export type EndpointPlace = { project: string; share: string; slug: string }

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
    'shares',
    encodeURIComponent(place.share),
    'endpoints',
    encodeURIComponent(place.slug),
    'data',
  ].join('/')
  const search = query.toString()
  return search ? `${path}?${search}` : path
}

/**
 * Calls an endpoint, as its consumers do. With fetch, not the typed client: the query
 * string holds the endpoint's own parameters, which the API schema cannot name.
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
      return body as QueryResult
    },
  })
}
