import type { QueryClient, QueryKey } from '@tanstack/react-query'
import type { Run } from '@/api/client'
import type { VersionOwner } from '../versions/publishedTarget'

/** `runs` with `run` in place of the run it updates. */
export function replaceRun(runs: Run[] | undefined, run: Run): Run[] | undefined {
  return runs?.map((other) => (other.id === run.id ? run : other))
}

export const projectRunsKey = (project: string) => ['projects', project, 'runs'] as const

export const runKey = (project: string, runId: string) =>
  ['projects', project, 'runs', runId] as const

export const targetRunsKey = (owner: VersionOwner) =>
  ['projects', owner.project, owner.family, owner.slug, 'runs'] as const

/** Shows a newly started run in the target/job list and run detail cache, and refreshes project runs. */
export function recordStartedRun(
  queryClient: QueryClient,
  project: string,
  listKey: QueryKey,
  run: Run,
) {
  queryClient.setQueryData<Run[]>(listKey, (runs) => [run, ...(runs ?? [])])
  queryClient.setQueryData(runKey(project, run.id), run)
  void queryClient.invalidateQueries({ queryKey: projectRunsKey(project), exact: true })
}

/** Replaces a canceled run in the target/job list and run detail cache, and refreshes project runs. */
export function recordCanceledRun(
  queryClient: QueryClient,
  project: string,
  listKey: QueryKey,
  run: Run,
) {
  queryClient.setQueryData<Run[]>(listKey, (runs) => replaceRun(runs, run))
  queryClient.setQueryData(runKey(project, run.id), run)
  void queryClient.invalidateQueries({ queryKey: projectRunsKey(project), exact: true })
}
