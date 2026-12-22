import { queryOptions, useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query'
import {
  api,
  unwrap,
  type Ingestion,
  type IngestionCreate,
  type IngestionRunRequest,
  type IngestionUpdate,
} from '@/api/client'
import { isActive, useCancelListRun } from '@/features/runs/api'
import { recordStartedRun, targetRunsKey } from '@/features/runs/runCache'

export const ingestionsQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'ingestions'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/ingestions', {
          params: { path: { project_id: project } },
        }),
      ),
  })

export const ingestionQuery = (project: string, id: string) =>
  queryOptions({
    queryKey: ['projects', project, 'ingestions', id],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/ingestions/{ingestion_id}', {
          params: { path: { project_id: project, ingestion_id: id } },
        }),
      ),
  })

/** The latest runs. Polls while one of them is still queued or running. */
export const runsQuery = (project: string, id: string) =>
  queryOptions({
    queryKey: targetRunsKey({ project, family: 'ingestions', id }),
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/ingestions/{ingestion_id}/runs', {
          params: { path: { project_id: project, ingestion_id: id }, query: { limit: 20 } },
        }),
      ),
    refetchInterval: (query) => (query.state.data?.some(isActive) ? 2000 : false),
  })

function saved(queryClient: QueryClient, project: string, ingestion: Ingestion) {
  queryClient.setQueryData(ingestionQuery(project, ingestion.id).queryKey, ingestion)
  return queryClient.invalidateQueries({ queryKey: ingestionsQuery(project).queryKey, exact: true })
}

export function useCreateIngestion(project: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: IngestionCreate) =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/ingestions', {
          params: { path: { project_id: project } },
          body,
        }),
      ),
    onSuccess: (ingestion) => saved(queryClient, project, ingestion),
  })
}

export function useUpdateIngestion(project: string, id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: IngestionUpdate) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_id}/ingestions/{ingestion_id}', {
          params: { path: { project_id: project, ingestion_id: id } },
          body,
        }),
      ),
    onSuccess: (ingestion) => saved(queryClient, project, ingestion),
  })
}

/** For DisplayNameForm: an update of the display name alone. */
export function useRenameIngestion(project: string, id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (displayName: string) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_id}/ingestions/{ingestion_id}', {
          params: { path: { project_id: project, ingestion_id: id } },
          body: { display_name: displayName },
        }),
      ),
    onSuccess: (ingestion) => saved(queryClient, project, ingestion),
  })
}

export function useDeleteIngestion(project: string, id: string) {
  const queryClient = useQueryClient()
  // Takes the typed name, as DeleteForm passes it, but the API asks for no confirmation.
  return useMutation<void, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_id}/ingestions/{ingestion_id}', {
          params: { path: { project_id: project, ingestion_id: id } },
        }),
      ),
    onSuccess: () => {
      queryClient.setQueryData(ingestionsQuery(project).queryKey, (ingestions) =>
        ingestions?.filter((ingestion) => ingestion.id !== id),
      )
      return queryClient.invalidateQueries({
        queryKey: ingestionsQuery(project).queryKey,
        exact: true,
      })
    },
  })
}

export function useStartRun(project: string, id: string) {
  const queryClient = useQueryClient()
  const listKey = targetRunsKey({ project, family: 'ingestions', id })
  return useMutation({
    mutationFn: (body?: IngestionRunRequest) =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/ingestions/{ingestion_id}/runs', {
          params: { path: { project_id: project, ingestion_id: id } },
          body,
        }),
      ),
    onSuccess: (run) => recordStartedRun(queryClient, project, listKey, run),
  })
}

export function useCancelRun(project: string, id: string) {
  return useCancelListRun(project, targetRunsKey({ project, family: 'ingestions', id }))
}
