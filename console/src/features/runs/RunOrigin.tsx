import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import type { Run } from '@/api/client'
import { jobsQuery } from '@/features/jobs/api'
import { formatDateTime } from '@/lib/format'
import { CAUSE_LABELS, describeParameters } from '@/features/runs/runs'

/** How a run came about: Run now, or a job's schedule, after trigger or retry; and what
 * it was asked to do, when that is not the whole target. */
export function RunOrigin({ project, run }: { project: string; run: Run }) {
  const { data: jobs } = useQuery(jobsQuery(project))
  const job = run.job_id ? jobs?.find((j) => j.id === run.job_id) : undefined
  const parameters = describeParameters(run.parameters)
  // A retry waits its delay in the queue.
  const waitsUntil =
    run.status === 'queued' && run.not_before && run.not_before > run.created_at
      ? run.not_before
      : null

  return (
    <span className="block text-xs text-muted">
      {CAUSE_LABELS[run.cause]}
      {run.attempt > 1 && `, attempt ${run.attempt}`}
      {job && (
        <>
          {' of job '}
          <Link to="/p/$project/jobs/$job" params={{ project, job: job.slug }}>
            {job.display_name}
          </Link>
        </>
      )}
      {parameters && <> · {parameters}</>}
      {waitsUntil && <> · waits until {formatDateTime(waitsUntil)}</>}
    </span>
  )
}
