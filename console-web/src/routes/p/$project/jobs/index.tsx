import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { jobsQuery, useCreateJob } from '../../../../api/jobs'
import { useCanManageProject } from '../../../../api/members'
import { pipelinesQuery } from '../../../../api/pipelines'
import { transformationsQuery } from '../../../../api/transformations'
import { JobForm } from '../../../../components/JobForm'
import { formatDateTime } from '../../../../lib/format'
import { describeTrigger, nextRunAt, toJobCreate } from '../../../../lib/jobs'

export const Route = createFileRoute('/p/$project/jobs/')({
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(jobsQuery(params.project)),
      // The targets, for the table and the new job form.
      context.queryClient.ensureQueryData(pipelinesQuery(params.project)),
      context.queryClient.ensureQueryData(transformationsQuery(params.project)),
    ]),
  component: JobsPage,
})

function JobsPage() {
  const { project: projectSlug } = Route.useParams()
  const { data: jobs } = useSuspenseQuery(jobsQuery(projectSlug))
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <p className="muted">
        A job runs a pipeline or a transformation by itself: on a schedule, or after another
        one succeeds. It can try a failed run again. Every member can see jobs and start one;
        the owners set them up.
      </p>
      {jobs.length === 0 ? (
        <p className="muted">
          No jobs yet
          {canManage ? '; create the first one below.' : '. The project owners create them.'}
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
                    {!job.enabled && <span className="badge badge-cancelled">disabled</span>}
                  </td>
                  <td>
                    {job.pipeline ? (
                      <Link
                        to="/p/$project/pipelines/$pipeline"
                        params={{ project: projectSlug, pipeline: job.pipeline }}
                      >
                        pipeline {job.pipeline}
                      </Link>
                    ) : (
                      <Link
                        to="/p/$project/transformations/$transformation"
                        params={{ project: projectSlug, transformation: job.transformation ?? '' }}
                      >
                        transformation {job.transformation}
                      </Link>
                    )}
                  </td>
                  <td>
                    {job.triggers.length === 0 ? (
                      <span className="muted">when started</span>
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
      {canManage && <CreateJobForm projectSlug={projectSlug} />}
    </>
  )
}

function CreateJobForm({ projectSlug }: { projectSlug: string }) {
  const navigate = useNavigate()
  const create = useCreateJob(projectSlug)

  return (
    <section className="card">
      <h2>New job</h2>
      <JobForm
        projectSlug={projectSlug}
        pending={create.isPending}
        error={create.error}
        submitLabel="Create job"
        onSubmit={(values) =>
          create.mutate(toJobCreate(values), {
            onSuccess: (job) =>
              navigate({
                to: '/p/$project/jobs/$job',
                params: { project: projectSlug, job: job.slug },
              }),
          })
        }
      />
    </section>
  )
}
