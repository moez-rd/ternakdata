import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import type { Run } from '@/api/client'
import { jobsQuery } from '@/features/jobs/api'
import { CAUSE_LABELS } from '@/features/runs/runs'

/** The ingestion or transformation a run executes, as a link to it. */
export function RunTarget({ project, run }: { project: string; run: Run }) {
  const { kind, id, display_name: name } = run.target
  return (
    <span className="whitespace-nowrap">
      {kind === 'ingestion' ? (
        <Link to="/p/$project/ingestions/$ingestion" params={{ project, ingestion: id }}>
          {name}
        </Link>
      ) : (
        <Link to="/p/$project/transformations/$transformation" params={{ project, transformation: id }}>
          {name}
        </Link>
      )}{' '}
      <span className="text-sm text-muted">{kind}</span>
    </span>
  )
}

/** Who started a run: the person or service account who clicked Run now, the job whose
 * trigger or retry did, or both for Run now on a job. */
export function RunStartedBy({ project, run }: { project: string; run: Run }) {
  const { data: jobs } = useQuery(jobsQuery(project))
  const job = run.job_id ? jobs?.find((each) => each.id === run.job_id) : undefined
  const starter = run.started_by
  const who = starter ? (starter.name ?? starter.display_name ?? starter.email) : null
  const jobLink = job && (
    <Link to="/p/$project/jobs/$job" params={{ project, job: job.id }}>
      {job.display_name}
    </Link>
  )

  if (who) {
    return (
      <span>
        {who}
        {jobLink && <span className="text-muted"> · job </span>}
        {jobLink}
      </span>
    )
  }
  return (
    <span>
      {jobLink ? (
        <>
          <span className="text-muted">Job </span>
          {jobLink}
        </>
      ) : (
        <span className="text-muted">-</span>
      )}
      {run.cause !== 'manual' && <span className="text-muted"> · {CAUSE_LABELS[run.cause].toLowerCase()}</span>}
      {run.attempt > 1 && <span className="text-muted">, attempt {run.attempt}</span>}
    </span>
  )
}
