import { queryOptions, useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query'
import {
  api,
  unwrap,
  type Ingestion,
  type IngestionCreate,
  type IngestionRunRequest,
  type IngestionUpdate,
} from '@/api/client'
import { cancelRun, isActive, projectRunsQuery, replaceRun, runQuery } from '@/features/runs/api'

export const ingestionsQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'ingestions'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/ingestions', {
          params: { path: { project_slug: project } },
        }),
      ),
  })

export const ingestionQuery = (project: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'ingestions', slug],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/ingestions/{slug}', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
  })

/** The latest runs. Polls while one of them is still queued or running. */
export const runsQuery = (project: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'ingestions', slug, 'runs'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/ingestions/{slug}/runs', {
          params: { path: { project_slug: project, slug }, query: { limit: 20 } },
        }),
      ),
    refetchInterval: (query) => (query.state.data?.some(isActive) ? 2000 : false),
  })

function saved(queryClient: QueryClient, project: string, ingestion: Ingestion) {
  queryClient.setQueryData(ingestionQuery(project, ingestion.slug).queryKey, ingestion)
  return queryClient.invalidateQueries({ queryKey: ingestionsQuery(project).queryKey, exact: true })
}

export function useCreateIngestion(project: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: IngestionCreate) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/ingestions', {
          params: { path: { project_slug: project } },
          body,
        }),
      ),
    onSuccess: (ingestion) => saved(queryClient, project, ingestion),
  })
}

export function useUpdateIngestion(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: IngestionUpdate) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_slug}/ingestions/{slug}', {
          params: { path: { project_slug: project, slug } },
          body,
        }),
      ),
    onSuccess: (ingestion) => saved(queryClient, project, ingestion),
  })
}

/** For DisplayNameForm: an update of the display name alone. */
export function useRenameIngestion(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (displayName: string) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_slug}/ingestions/{slug}', {
          params: { path: { project_slug: project, slug } },
          body: { display_name: displayName },
        }),
      ),
    onSuccess: (ingestion) => saved(queryClient, project, ingestion),
  })
}

export function useDeleteIngestion(project: string, slug: string) {
  const queryClient = useQueryClient()
  // Takes the typed slug, as DeleteForm passes it, but the API asks for no confirmation.
  return useMutation<void, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_slug}/ingestions/{slug}', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
    onSuccess: () => {
      queryClient.setQueryData(ingestionsQuery(project).queryKey, (ingestions) =>
        ingestions?.filter((ingestion) => ingestion.slug !== slug),
      )
      return queryClient.invalidateQueries({
        queryKey: ingestionsQuery(project).queryKey,
        exact: true,
      })
    },
  })
}

export function useStartRun(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body?: IngestionRunRequest) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/ingestions/{slug}/runs', {
          params: { path: { project_slug: project, slug } },
          body,
        }),
      ),
    onSuccess: (run) => {
      // Show the new run at once; polling takes over from there.
      queryClient.setQueryData(runsQuery(project, slug).queryKey, (runs) => [run, ...(runs ?? [])])
      queryClient.setQueryData(runQuery(project, run.id).queryKey, run)
      void queryClient.invalidateQueries({ queryKey: projectRunsQuery(project).queryKey, exact: true })
    },
  })
}

export function useCancelRun(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (runId: string) => cancelRun(project, runId),
    onSuccess: (run) => {
      queryClient.setQueryData(runsQuery(project, slug).queryKey, (runs) => replaceRun(runs, run))
      queryClient.setQueryData(runQuery(project, run.id).queryKey, run)
      void queryClient.invalidateQueries({ queryKey: projectRunsQuery(project).queryKey, exact: true })
    },
  })
}
