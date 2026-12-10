import { queryOptions, useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query'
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
} from '@/api/client'

export const endpointsQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'endpoints'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/endpoints', {
          params: { path: { project_slug: project } },
        }),
      ),
  })

export const endpointQuery = (project: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'endpoints', slug],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/endpoints/{slug}', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
  })

/** Who may call the endpoint besides the project's members. */
export const consumersQuery = (project: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'endpoints', slug, 'consumers'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/endpoints/{slug}/consumers', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
  })

/** The endpoints of any project shared with the logged-in user, as a consumer. */
export const sharedEndpointsQuery = () =>
  queryOptions({
    queryKey: ['endpoints', 'shared'],
    queryFn: () => unwrap(api.GET('/api/v1/endpoints')),
  })

function saved(queryClient: QueryClient, project: string, endpoint: Endpoint) {
  queryClient.setQueryData(endpointQuery(project, endpoint.slug).queryKey, endpoint)
  return queryClient.invalidateQueries({
    queryKey: endpointsQuery(project).queryKey,
    exact: true,
  })
}

export function useCreateEndpoint(project: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: EndpointCreate) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/endpoints', {
          params: { path: { project_slug: project } },
          body,
        }),
      ),
    onSuccess: (endpoint) => saved(queryClient, project, endpoint),
  })
}

export function useUpdateEndpoint(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: EndpointUpdate) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_slug}/endpoints/{slug}', {
          params: { path: { project_slug: project, slug } },
          body,
        }),
      ),
    onSuccess: (endpoint) => saved(queryClient, project, endpoint),
  })
}

/** For DisplayNameForm: an update of the display name alone. */
export function useRenameEndpoint(project: string, slug: string) {
  const update = useUpdateEndpoint(project, slug)
  return useMutation({
    mutationFn: (displayName: string) => update.mutateAsync({ display_name: displayName }),
  })
}

export function useDeleteEndpoint(project: string, slug: string) {
  const queryClient = useQueryClient()
  // Takes the typed slug, as DeleteForm passes it, but the API asks for no confirmation.
  return useMutation<void, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_slug}/endpoints/{slug}', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
    onSuccess: () => {
      queryClient.setQueryData(endpointsQuery(project).queryKey, (endpoints) =>
        endpoints?.filter((endpoint) => endpoint.slug !== slug),
      )
      return queryClient.invalidateQueries({
        queryKey: endpointsQuery(project).queryKey,
        exact: true,
      })
    },
  })
}

export function useAddConsumer(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ConsumerAdd) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/endpoints/{slug}/consumers', {
          params: { path: { project_slug: project, slug } },
          body,
        }),
      ),
    onSuccess: () =>
      queryClient.invalidateQueries({
        queryKey: consumersQuery(project, slug).queryKey,
      }),
  })
}

export function useRemoveConsumer(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (userId: string) =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_slug}/endpoints/{slug}/consumers/{user_id}', {
          params: { path: { project_slug: project, slug, user_id: userId } },
        }),
      ),
    onSuccess: () =>
      queryClient.invalidateQueries({
        queryKey: consumersQuery(project, slug).queryKey,
      }),
  })
}

/** How a call is made: values for the parameters, as text, and how to answer. */
export type EndpointCall = {
  values: Record<string, string>
  format?: 'json' | 'csv'
  limit?: number
}

/**
 * The URL of a call, from this origin. A parameter left empty is left out, so the
 * endpoint uses its default.
 */
export function endpointDataUrl(project: string, slug: string, call: EndpointCall): string {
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
  const path = `/api/v1/projects/${encodeURIComponent(project)}/endpoints/${encodeURIComponent(slug)}/data`
  const search = query.toString()
  return search ? `${path}?${search}` : path
}

/**
 * Calls an endpoint, as its consumers do. With fetch, not the typed client: the query
 * string holds the endpoint's own parameters, which the API schema cannot name.
 */
export function useCallEndpoint(project: string, slug: string) {
  return useMutation({
    mutationFn: async (call: EndpointCall): Promise<QueryResult> => {
      const response = await fetch(endpointDataUrl(project, slug, { ...call, format: 'json' }))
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
