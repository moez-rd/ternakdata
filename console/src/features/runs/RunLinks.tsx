import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import type { Run } from '@/api/client'
import { jobsQuery } from '@/features/jobs/api'
import { targetNoun } from '@/features/jobs/jobs'
import { CAUSE_LABELS } from '@/features/runs/runs'
import { TargetLink } from '@/features/runs/TargetLink'

/** The target a run executes, as a link to it. */
export function RunTarget({ project, run }: { project: string; run: Run }) {
  return (
    <span className="whitespace-nowrap">
      <TargetLink project={project} target={run.target} />{' '}
      <span className="text-sm text-muted">{targetNoun(run.target.kind)}</span>
    </span>
  )
}

/** Who started a run: the person or service account who clicked Run now, the job whose
 * trigger or retry did, or both for Run now on a job. The page of the job itself leaves out its
 * name. */
export function RunStartedBy({
  project,
  run,
  onJobPage = false,
}: {
  project: string
  run: Run
  onJobPage?: boolean
}) {
  const { data: jobs } = useQuery(jobsQuery(project))
  const job = run.job_id && !onJobPage ? jobs?.find((each) => each.id === run.job_id) : undefined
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
  if (onJobPage) {
    return (
      <span>
        {run.cause === 'manual' ? <span className="text-muted">-</span> : CAUSE_LABELS[run.cause]}
        {run.attempt > 1 && <span className="text-muted">, attempt {run.attempt}</span>}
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
