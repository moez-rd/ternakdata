import { useSuspenseQuery } from '@tanstack/react-query'
import { ingestionsQuery } from '@/features/ingestions/api'
import { jobsQuery } from '@/features/jobs/api'
import { targetKey, targetKeyOf, type TargetKey } from '@/features/jobs/jobs'
import { transformationsQuery } from '@/features/transformations/api'

export interface TargetOption {
  key: TargetKey
  label: string
}

/** The ingestions and transformations a job can run, and what it can run after: those, and
 * another job with its own Python file or notebook. `job` is the job's own id, once saved. */
export function useJobTargets(project: string, job?: string) {
  const { data: ingestions } = useSuspenseQuery(ingestionsQuery(project))
  const { data: transformations } = useSuspenseQuery(transformationsQuery(project))
  const { data: jobs } = useSuspenseQuery(jobsQuery(project))
  const upstreams: TargetOption[] = [
    ...ingestions.map(({ id, display_name }) => ({
      key: targetKey('ingestion', id),
      label: `Ingestion ${display_name}`,
    })),
    ...transformations.map(({ id, display_name }) => ({
      key: targetKey('transformation', id),
      label: `Transformation ${display_name}`,
    })),
    ...jobs
      .filter((other) => other.script && other.id !== job)
      .map(({ target, display_name }) => ({
        key: targetKeyOf(target),
        label: `Job ${display_name}`,
      })),
  ]
  return { ingestions, transformations, upstreams }
}
