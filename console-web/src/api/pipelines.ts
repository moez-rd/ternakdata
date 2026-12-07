import { queryOptions, useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query'
import {
  api,
  unwrap,
  type Pipeline,
  type PipelineCreate,
  type PipelineRunRequest,
  type PipelineUpdate,
} from './client'
import { isActive, replaceRun } from './runs'

export const pipelinesQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'pipelines'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/pipelines', {
          params: { path: { project_slug: project } },
        }),
      ),
  })

export const pipelineQuery = (project: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'pipelines', slug],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/pipelines/{slug}', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
  })

/** The latest runs. Polls while one of them is still queued or running. */
export const runsQuery = (project: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'pipelines', slug, 'runs'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/pipelines/{slug}/runs', {
          params: { path: { project_slug: project, slug }, query: { limit: 20 } },
        }),
      ),
    refetchInterval: (query) => (query.state.data?.some(isActive) ? 2000 : false),
  })

function saved(queryClient: QueryClient, project: string, pipeline: Pipeline) {
  queryClient.setQueryData(pipelineQuery(project, pipeline.slug).queryKey, pipeline)
  return queryClient.invalidateQueries({ queryKey: pipelinesQuery(project).queryKey, exact: true })
}

export function useCreatePipeline(project: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: PipelineCreate) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/pipelines', {
          params: { path: { project_slug: project } },
          body,
        }),
      ),
    onSuccess: (pipeline) => saved(queryClient, project, pipeline),
  })
}

export function useUpdatePipeline(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: PipelineUpdate) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_slug}/pipelines/{slug}', {
          params: { path: { project_slug: project, slug } },
          body,
        }),
      ),
    onSuccess: (pipeline) => saved(queryClient, project, pipeline),
  })
}

/** For DisplayNameForm: an update of the display name alone. */
export function useRenamePipeline(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (displayName: string) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_slug}/pipelines/{slug}', {
          params: { path: { project_slug: project, slug } },
          body: { display_name: displayName },
        }),
      ),
    onSuccess: (pipeline) => saved(queryClient, project, pipeline),
  })
}

export function useDeletePipeline(project: string, slug: string) {
  const queryClient = useQueryClient()
  // Takes the typed slug, as DeleteForm passes it, but the API asks for no confirmation.
  return useMutation<void, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_slug}/pipelines/{slug}', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
    onSuccess: () => {
      queryClient.setQueryData(pipelinesQuery(project).queryKey, (pipelines) =>
        pipelines?.filter((pipeline) => pipeline.slug !== slug),
      )
      return queryClient.invalidateQueries({
        queryKey: pipelinesQuery(project).queryKey,
        exact: true,
      })
    },
  })
}

export function useStartRun(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body?: PipelineRunRequest) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/pipelines/{slug}/runs', {
          params: { path: { project_slug: project, slug } },
          body,
        }),
      ),
    onSuccess: (run) => {
      // Show the new run at once; polling takes over from there.
      queryClient.setQueryData(runsQuery(project, slug).queryKey, (runs) => [run, ...(runs ?? [])])
    },
  })
}

export function useCancelRun(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (runId: string) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/pipelines/{slug}/runs/{run_id}/cancel', {
          params: { path: { project_slug: project, slug, run_id: runId } },
        }),
      ),
    onSuccess: (run) => {
      queryClient.setQueryData(runsQuery(project, slug).queryKey, (runs) => replaceRun(runs, run))
    },
  })
}
