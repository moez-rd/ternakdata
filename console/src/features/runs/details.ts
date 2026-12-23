import type { Run } from '@/api/client'

// A run's details are its parameters, error, result, log and output: the API leaves them out
// for whoever may not use the account it runs as. What is left out must not read as nothing.

/** Who can see the run's details, to a caller who cannot. Undefined when they are shown. */
export function hiddenDetails(
  run: Pick<Run, 'details_visible' | 'run_as' | 'started_at'>,
): string | undefined {
  if (run.details_visible) {
    return undefined
  }
  if (run.run_as) {
    return `Only people who may use service account ${run.run_as.name} can see the details.`
  }
  return run.started_at
    ? 'Only project owners can see the details: the run has no service account on record.'
    : 'Only people who may use the service account of its target can see the details.'
}

/** The same for a list of runs, each reason once. */
export function hiddenInList(runs: readonly Parameters<typeof hiddenDetails>[0][]): string[] {
  return [...new Set(runs.map(hiddenDetails).filter((reason) => reason !== undefined))]
}

const isNotebookRun = (run: Pick<Run, 'main_file'>) => run.main_file?.endsWith('.ipynb') ?? false

/** Whether one of the runs ran a notebook, and so may have kept it. */
export function hasNotebookRuns(runs: readonly Pick<Run, 'main_file'>[]): boolean {
  return runs.some(isNotebookRun)
}

/** The executed notebook of a run, in a list: there to open, hidden from the caller, or null when
 * the run kept none, as while it goes on. */
export function notebookOf(
  run: Pick<Run, 'main_file' | 'status' | 'details_visible' | 'code_version' | 'commit'>,
): 'shown' | 'hidden' | null {
  if (
    !isNotebookRun(run) ||
    (run.status !== 'succeeded' && run.status !== 'failed') ||
    // It failed before it had the notebook to run.
    (run.code_version === null && run.commit === null)
  ) {
    return null
  }
  return run.details_visible ? 'shown' : 'hidden'
}
