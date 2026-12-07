import { queryOptions, useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query'
import {
  api,
  unwrap,
  type Transformation,
  type TransformationCreate,
  type TransformationRunRequest,
  type TransformationUpdate,
} from './client'
import { isActive, replaceRun } from './runs'

export const transformationsQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'transformations'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/transformations', {
          params: { path: { project_slug: project } },
        }),
      ),
  })

export const transformationQuery = (project: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'transformations', slug],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/transformations/{slug}', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
  })

/** The latest runs. Polls while one of them is still queued or running. */
export const transformationRunsQuery = (project: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'transformations', slug, 'runs'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/transformations/{slug}/runs', {
          params: { path: { project_slug: project, slug }, query: { limit: 20 } },
        }),
      ),
    refetchInterval: (query) => (query.state.data?.some(isActive) ? 2000 : false),
  })

function saved(queryClient: QueryClient, project: string, transformation: Transformation) {
  queryClient.setQueryData(
    transformationQuery(project, transformation.slug).queryKey,
    transformation,
  )
  return queryClient.invalidateQueries({
    queryKey: transformationsQuery(project).queryKey,
    exact: true,
  })
}

export function useCreateTransformation(project: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: TransformationCreate) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/transformations', {
          params: { path: { project_slug: project } },
          body,
        }),
      ),
    onSuccess: (transformation) => saved(queryClient, project, transformation),
  })
}

export function useUpdateTransformation(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: TransformationUpdate) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_slug}/transformations/{slug}', {
          params: { path: { project_slug: project, slug } },
          body,
        }),
      ),
    onSuccess: (transformation) => saved(queryClient, project, transformation),
  })
}

/** For DisplayNameForm: an update of the display name alone. */
export function useRenameTransformation(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (displayName: string) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_slug}/transformations/{slug}', {
          params: { path: { project_slug: project, slug } },
          body: { display_name: displayName },
        }),
      ),
    onSuccess: (transformation) => saved(queryClient, project, transformation),
  })
}

export function useDeleteTransformation(project: string, slug: string) {
  const queryClient = useQueryClient()
  // Takes the typed slug, as DeleteForm passes it, but the API asks for no confirmation.
  return useMutation<void, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_slug}/transformations/{slug}', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
    onSuccess: () => {
      queryClient.setQueryData(transformationsQuery(project).queryKey, (transformations) =>
        transformations?.filter((transformation) => transformation.slug !== slug),
      )
      return queryClient.invalidateQueries({
        queryKey: transformationsQuery(project).queryKey,
        exact: true,
      })
    },
  })
}

export function useStartTransformationRun(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body?: TransformationRunRequest) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/transformations/{slug}/runs', {
          params: { path: { project_slug: project, slug } },
          body,
        }),
      ),
    onSuccess: (run) => {
      // Show the new run at once; polling takes over from there.
      queryClient.setQueryData(transformationRunsQuery(project, slug).queryKey, (runs) => [
        run,
        ...(runs ?? []),
      ])
    },
  })
}

export function useCancelTransformationRun(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (runId: string) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/transformations/{slug}/runs/{run_id}/cancel', {
          params: { path: { project_slug: project, slug, run_id: runId } },
        }),
      ),
    onSuccess: (run) => {
      queryClient.setQueryData(transformationRunsQuery(project, slug).queryKey, (runs) =>
        replaceRun(runs, run),
      )
    },
  })
}
