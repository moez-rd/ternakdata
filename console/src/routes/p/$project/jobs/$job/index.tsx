import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { Details } from '@/components/ui/Details'
import { jobQuery } from '@/features/jobs/api'
import { describeRetries, describeTrigger } from '@/features/jobs/jobs'
import { JobTarget } from '@/features/jobs/JobTarget'
import { describeParameters } from '@/features/runs/runs'
import { formatDateTime } from '@/lib/format'

export const Route = createFileRoute('/p/$project/jobs/$job/')({
  component: JobOverview,
})

function JobOverview() {
  const { project, job: id } = Route.useParams()
  const { data: job } = useSuspenseQuery(jobQuery(project, id))
  const does = describeParameters(job.parameters)

  return (
    <Details>
      <dt>Status</dt>
      <dd>{job.enabled ? 'enabled' : 'disabled'}</dd>
      <dt>Runs</dt>
      <dd>
        <JobTarget project={project} job={job} />
        {does ? (
          <>
            : <code>{does}</code>
          </>
        ) : (
          job.target.kind === 'ingestion' && ', all its tables'
        )}
      </dd>
      <dt>When</dt>
      <dd>
        {job.triggers.length === 0 ? (
          <span className="text-muted">only when someone starts it</span>
        ) : (
          job.triggers.map((trigger, index) => (
            <div key={index}>
              {describeTrigger(trigger)}
              {trigger.kind === 'schedule' &&
                job.enabled &&
                (trigger.next_run_at ? (
                  <span className="text-muted">, next {formatDateTime(trigger.next_run_at)}</span>
                ) : (
                  <span className="text-muted">, next time not worked out yet</span>
                ))}
            </div>
          ))
        )}
      </dd>
      <dt>Tries again</dt>
      <dd>{describeRetries(job)}</dd>
      <dt>Created</dt>
      <dd>{formatDateTime(job.created_at)}</dd>
      <dt>Updated</dt>
      <dd>{formatDateTime(job.updated_at)}</dd>
    </Details>
  )
}
