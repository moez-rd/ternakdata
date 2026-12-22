import {
  keepPreviousData,
  type QueryClient,
  type QueryKey,
  queryOptions,
  useMutation,
  useQueryClient,
} from '@tanstack/react-query'
import {
  ApiError,
  api,
  type IngestionRunRequest,
  type Run,
  type RunLog,
  type TransformationRunRequest,
  unwrap,
} from '@/api/client'
import { asNotebook, type ExecutedNotebook } from '@/features/runs/notebook'
import {
  projectRunsKey,
  recordCanceledRun,
  recordStartedRun,
  replaceRun,
  runKey,
  targetRunsKey,
} from '@/features/runs/runCache'
import type { VersionOwner } from '@/features/versions/publishedTarget'

export { replaceRun }

const ACTIVE: Run['status'][] = ['queued', 'running']

/** Whether the run is still queued or running. */
export function isActive(run: Run): boolean {
  return ACTIVE.includes(run.status)
}

/** Whether the run waits for the orchestrator. No other run of its target may be queued
 * until it has started. */
export function isQueued(run: Run): boolean {
  return run.status === 'queued'
}

/** Cancels a queued run, or asks a running one to stop. */
export function cancelRun(project: string, runId: string): Promise<Run> {
  return unwrap(
    api.POST('/api/v1/projects/{project_id}/runs/{run_id}/cancel', {
      params: { path: { project_id: project, run_id: runId } },
    }),
  )
}

/** The most pieces of a log the API gives at once. */
const LOG_PAGE = 1000

function logPage(project: string, runId: string, after: number): Promise<RunLog[]> {
  return unwrap(
    api.GET('/api/v1/projects/{project_id}/runs/{run_id}/logs', {
      params: {
        path: { project_id: project, run_id: runId },
        query: { after, limit: LOG_PAGE },
      },
    }),
  )
}

/** A run's log so far: its text, and the seq of its last piece. */
export type LogText = { seq: number; text: string }

/**
 * A run's log. While the run goes on it asks every 1.5 s for the pieces written since,
 * and adds them to what it has. Once the run has ended it reads the log once more,
 * whole, for the pieces written last.
 */
export const runLogQuery = (queryClient: QueryClient, project: string, run: Run) => {
  const active = isActive(run)
  const queryKey = ['projects', project, 'runs', run.id, 'log', { active }] as const
  return queryOptions({
    queryKey,
    queryFn: async (): Promise<LogText> => {
      const known = queryClient.getQueryData<LogText>(queryKey) ?? { seq: 0, text: '' }
      let { seq, text } = known
      for (;;) {
        const pieces = await logPage(project, run.id, seq)
        for (const piece of pieces) {
          text += piece.text
          seq = piece.seq
        }
        if (pieces.length < LOG_PAGE) {
          return { seq, text }
        }
      }
    },
    refetchInterval: active ? 1500 : false,
    // Keeps the text in view while the log is read again once the run has ended.
    placeholderData: keepPreviousData,
  })
}

/** The URL of what a run kept, to save. */
export function runOutputUrl(project: string, runId: string): string {
  return `/api/v1/projects/${encodeURIComponent(project)}/runs/${encodeURIComponent(runId)}/output`
}

/**
 * What a run of a notebook kept: the executed notebook. Null when it kept none, as while
 * it runs. Read again once the run has ended.
 */
export const runOutputQuery = (project: string, run: Run) =>
  queryOptions({
    queryKey: ['projects', project, 'runs', run.id, 'output', { active: isActive(run) }] as const,
    queryFn: async (): Promise<ExecutedNotebook | null> => {
      try {
        const data = await unwrap(
          api.GET('/api/v1/projects/{project_id}/runs/{run_id}/output', {
            params: { path: { project_id: project, run_id: run.id } },
            parseAs: 'json',
          }),
        )
        const notebook = asNotebook(data)
        if (notebook === null) {
          throw new Error('The run kept something that is not a notebook')
        }
        return notebook
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) {
          return null
        }
        throw error
      }
    },
  })

/** The orchestrators running now; polled, as they come and go. */
export const orchestratorsQuery = () =>
  queryOptions({
    queryKey: ['orchestrators'],
    queryFn: () => unwrap(api.GET('/api/v1/orchestrators')),
    refetchInterval: 10_000,
  })

/** The project's latest runs, of every target. Polls while one of them goes on. */
export const projectRunsQuery = (project: string) =>
  queryOptions({
    queryKey: projectRunsKey(project),
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/runs', {
          params: { path: { project_id: project }, query: { limit: 100 } },
        }),
      ),
    refetchInterval: (query) => (query.state.data?.some(isActive) ? 3000 : false),
  })

/** One run. Polls while it is queued or running. */
export const runQuery = (project: string, runId: string) =>
  queryOptions({
    queryKey: runKey(project, runId),
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/runs/{run_id}', {
          params: { path: { project_id: project, run_id: runId } },
        }),
      ),
    refetchInterval: (query) => (query.state.data && isActive(query.state.data) ? 2000 : false),
  })

/** Cancels the run, or asks it to stop; the run page and the runs list show the answer. */
export function useCancelRun(project: string, runId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => cancelRun(project, runId),
    onSuccess: (run) => {
      queryClient.setQueryData(runKey(project, runId), run)
      void queryClient.invalidateQueries({ queryKey: projectRunsKey(project), exact: true })
    },
  })
}

/** Cancels a run shown in a target or job runs list and keeps all run caches in sync. */
export function useCancelListRun(project: string, listKey: QueryKey) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (runId: string) => cancelRun(project, runId),
    onSuccess: (run) => recordCanceledRun(queryClient, project, listKey, run),
  })
}

/** Starts a run of any target (ingestion or transformation) and updates the run caches. */
export function useStartTargetRun(owner: VersionOwner) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body?: IngestionRunRequest | TransformationRunRequest) =>
      unwrap(
        owner.family === 'ingestions'
          ? api.POST('/api/v1/projects/{project_id}/ingestions/{ingestion_id}/runs', {
              params: { path: { project_id: owner.project, ingestion_id: owner.id } },
              body: body as IngestionRunRequest | undefined,
            })
          : api.POST('/api/v1/projects/{project_id}/transformations/{transformation_id}/runs', {
              params: { path: { project_id: owner.project, transformation_id: owner.id } },
              body: body as TransformationRunRequest | undefined,
            }),
      ),
    onSuccess: (run) => recordStartedRun(queryClient, owner.project, targetRunsKey(owner), run),
  })
}
