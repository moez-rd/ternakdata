import { queryOptions, useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { api, unwrap, type Job, type JobCreate, type JobUpdate } from '@/api/client'
import { isActive, useCancelListRun } from '@/features/runs/api'
import { recordStartedRun } from '@/features/runs/runCache'

export const jobsQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'jobs'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/jobs', {
          params: { path: { project_slug: project } },
        }),
      ),
  })

/** A job. Polls while the orchestrator has yet to work out when a schedule fires next:
 * it does within seconds of a schedule being added or changed. */
export const jobQuery = (project: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'jobs', slug],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/jobs/{slug}', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
    refetchInterval: (query) => (query.state.data && unplanned(query.state.data) ? 3000 : false),
  })

function unplanned(job: Job): boolean {
  return (
    job.enabled &&
    job.triggers.some((trigger) => trigger.kind === 'schedule' && !trigger.next_run_at)
  )
}

/** The job's latest runs. Polls while one of them is still queued or running. */
export const jobRunsQuery = (project: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'jobs', slug, 'runs'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/jobs/{slug}/runs', {
          params: { path: { project_slug: project, slug }, query: { limit: 20 } },
        }),
      ),
    refetchInterval: (query) => (query.state.data?.some(isActive) ? 2000 : false),
  })

function saved(queryClient: QueryClient, project: string, job: Job) {
  queryClient.setQueryData(jobQuery(project, job.slug).queryKey, job)
  return queryClient.invalidateQueries({ queryKey: jobsQuery(project).queryKey, exact: true })
}

export function useCreateJob(project: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: JobCreate) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/jobs', {
          params: { path: { project_slug: project } },
          body,
        }),
      ),
    onSuccess: (job) => saved(queryClient, project, job),
  })
}

export function useUpdateJob(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: JobUpdate) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_slug}/jobs/{slug}', {
          params: { path: { project_slug: project, slug } },
          body,
        }),
      ),
    onSuccess: (job) => {
      // Disabling cancels the runs that wait.
      void queryClient.invalidateQueries({ queryKey: jobRunsQuery(project, slug).queryKey })
      return saved(queryClient, project, job)
    },
  })
}

/** For DisplayNameForm: an update of the display name alone. */
export function useRenameJob(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (displayName: string) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_slug}/jobs/{slug}', {
          params: { path: { project_slug: project, slug } },
          body: { display_name: displayName },
        }),
      ),
    onSuccess: (job) => saved(queryClient, project, job),
  })
}

export function useDeleteJob(project: string, slug: string) {
  const queryClient = useQueryClient()
  // Takes the typed slug, as DeleteForm passes it, but the API asks for no confirmation.
  return useMutation<void, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_slug}/jobs/{slug}', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
    onSuccess: () => {
      queryClient.setQueryData(jobsQuery(project).queryKey, (jobs) =>
        jobs?.filter((job) => job.slug !== slug),
      )
      return queryClient.invalidateQueries({ queryKey: jobsQuery(project).queryKey, exact: true })
    },
  })
}

export function useStartJobRun(project: string, slug: string) {
  const queryClient = useQueryClient()
  const listKey = jobRunsQuery(project, slug).queryKey
  return useMutation({
    mutationFn: () =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/jobs/{slug}/runs', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
    onSuccess: (run) => recordStartedRun(queryClient, project, listKey, run),
  })
}

export function useCancelJobRun(project: string, slug: string) {
  return useCancelListRun(project, jobRunsQuery(project, slug).queryKey)
}
