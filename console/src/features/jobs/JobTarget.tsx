import type { Job } from '@/api/client'
import { TargetLink } from '@/features/runs/TargetLink'

/** What a job runs: a link to its ingestion or transformation, or where its script's file is. */
export function JobTarget({ project, job }: { project: string; job: Job }) {
  if (job.script) {
    return <code className="wrap-anywhere">{job.script.code_location}</code>
  }
  return (
    <TargetLink project={project} target={job.target}>
      {job.target.kind} {job.target.display_name}
    </TargetLink>
  )
}
