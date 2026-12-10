import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useCreateJob } from '../../../../api/jobs'
import { useCanManageProject } from '../../../../api/members'
import { pipelinesQuery } from '../../../../api/pipelines'
import { transformationsQuery } from '../../../../api/transformations'
import { Card } from '../../../../components/Card'
import { JobForm } from '../../../../components/JobForm'
import { PageHeader } from '../../../../components/PageHeader'
import { toJobCreate } from '../../../../lib/jobs'

export const Route = createFileRoute('/p/$project/jobs/new')({
  // What a job can run.
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(pipelinesQuery(params.project)),
      context.queryClient.ensureQueryData(transformationsQuery(params.project)),
    ]),
  component: NewJobPage,
})

function NewJobPage() {
  const { project: projectSlug } = Route.useParams()
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <PageHeader
        back={
          <Link to="/p/$project/jobs" params={{ project: projectSlug }}>
            Jobs
          </Link>
        }
        title="New job"
      />
      {canManage ? (
        <CreateJobForm projectSlug={projectSlug} />
      ) : (
        <p className="text-muted">Only the project owners create jobs.</p>
      )}
    </>
  )
}

function CreateJobForm({ projectSlug }: { projectSlug: string }) {
  const navigate = useNavigate()
  const create = useCreateJob(projectSlug)

  return (
    <Card>
      <JobForm
        projectSlug={projectSlug}
        pending={create.isPending}
        error={create.error}
        submitLabel="Create job"
        onCancel={() => navigate({ to: '/p/$project/jobs', params: { project: projectSlug } })}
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
    </Card>
  )
}
