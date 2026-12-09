import { keepPreviousData, queryOptions, type QueryClient } from '@tanstack/react-query'
import { api, unwrap, type Run, type RunLog } from './client'

const ACTIVE: Run['status'][] = ['queued', 'running']

/** Whether the run, of a pipeline or a transformation, is still queued or running. */
export function isActive(run: Run): boolean {
  return ACTIVE.includes(run.status)
}

/** Whether the run waits for the orchestrator. No other run of its target may be queued
 * until it has started. */
export function isQueued(run: Run): boolean {
  return run.status === 'queued'
}

/** `runs` with `run` in place of the run it updates. */
export function replaceRun(runs: Run[] | undefined, run: Run): Run[] | undefined {
  return runs?.map((other) => (other.id === run.id ? run : other))
}

/** What a run runs: a pipeline or a transformation of a project. */
export type RunTarget = {
  kind: 'pipeline' | 'transformation'
  project: string
  slug: string
}

/** Cancels a queued run, or asks a running one to stop. */
export function cancelRun(target: RunTarget, runId: string): Promise<Run> {
  const path = { project_slug: target.project, slug: target.slug, run_id: runId }
  return target.kind === 'pipeline'
    ? unwrap(
        api.POST('/api/v1/projects/{project_slug}/pipelines/{slug}/runs/{run_id}/cancel', {
          params: { path },
        }),
      )
    : unwrap(
        api.POST('/api/v1/projects/{project_slug}/transformations/{slug}/runs/{run_id}/cancel', {
          params: { path },
        }),
      )
}

/** The most pieces of a log the API gives at once. */
const LOG_PAGE = 1000

function logPage(target: RunTarget, runId: string, after: number): Promise<RunLog[]> {
  const params = {
    path: { project_slug: target.project, slug: target.slug, run_id: runId },
    query: { after, limit: LOG_PAGE },
  }
  return target.kind === 'pipeline'
    ? unwrap(api.GET('/api/v1/projects/{project_slug}/pipelines/{slug}/runs/{run_id}/logs', { params }))
    : unwrap(
        api.GET('/api/v1/projects/{project_slug}/transformations/{slug}/runs/{run_id}/logs', {
          params,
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
export const runLogQuery = (queryClient: QueryClient, target: RunTarget, run: Run) => {
  const active = isActive(run)
  const queryKey = [
    'projects',
    target.project,
    `${target.kind}s`,
    target.slug,
    'runs',
    run.id,
    'log',
    { active },
  ] as const
  return queryOptions({
    queryKey,
    queryFn: async (): Promise<LogText> => {
      const known = queryClient.getQueryData<LogText>(queryKey) ?? { seq: 0, text: '' }
      let { seq, text } = known
      for (;;) {
        const pieces = await logPage(target, run.id, seq)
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
