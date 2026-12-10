import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { jobsQuery } from '../../../../api/jobs'
import { useCanManageProject } from '../../../../api/members'
import { Icon } from '../../../../components/Icon'
import { PageHeader } from '../../../../components/PageHeader'
import { formatDateTime } from '../../../../lib/format'
import { describeTrigger, nextRunAt } from '../../../../lib/jobs'
import { badgeStyles, buttonStyles } from '../../../../lib/styles'

export const Route = createFileRoute('/p/$project/jobs/')({
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(jobsQuery(params.project)),
  component: JobsPage,
})

function JobsPage() {
  const { project: projectSlug } = Route.useParams()
  const { data: jobs } = useSuspenseQuery(jobsQuery(projectSlug))
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <PageHeader
        title="Jobs"
        action={
          canManage && (
            <Link to="/p/$project/jobs/new" params={{ project: projectSlug }} className={buttonStyles()}>
              <Icon name="plus" />
              New job
            </Link>
          )
        }
      />
      <p className="text-muted">
        A job runs a pipeline or a transformation by itself: on a schedule, or after another
        one succeeds. It can try a failed run again. Every member can see jobs and start one;
        the owners set them up.
      </p>
      {jobs.length === 0 ? (
        <p className="text-muted">
          No jobs yet
          {canManage ? '.' : '. The project owners create them.'}
        </p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Runs</th>
              <th>When</th>
              <th>Next</th>
            </tr>
          </thead>
          <tbody>
            {jobs.map((job) => {
              const next = job.enabled ? nextRunAt(job) : null
              return (
                <tr key={job.id}>
                  <td>
                    <Link
                      to="/p/$project/jobs/$job"
                      params={{ project: projectSlug, job: job.slug }}
                    >
                      {job.display_name}
                    </Link>
                    {!job.enabled && <span className={badgeStyles('neutral', 'ml-1.5')}>disabled</span>}
                  </td>
                  <td>
                    {job.target.kind === 'pipeline' ? (
                      <Link
                        to="/p/$project/pipelines/$pipeline"
                        params={{ project: projectSlug, pipeline: job.target.slug }}
                      >
                        pipeline {job.target.slug}
                      </Link>
                    ) : (
                      <Link
                        to="/p/$project/transformations/$transformation"
                        params={{ project: projectSlug, transformation: job.target.slug }}
                      >
                        transformation {job.target.slug}
                      </Link>
                    )}
                  </td>
                  <td>
                    {job.triggers.length === 0 ? (
                      <span className="text-muted">when started</span>
                    ) : (
                      job.triggers.map((trigger, index) => (
                        <div key={index}>{describeTrigger(trigger)}</div>
                      ))
                    )}
                  </td>
                  <td>{next ? formatDateTime(next) : '—'}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
    </>
  )
}
