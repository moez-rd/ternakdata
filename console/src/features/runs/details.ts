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
