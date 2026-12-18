import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useCreateJob } from '@/features/jobs/api'
import { useCanManageProject } from '@/features/projects/api'
import { ingestionsQuery } from '@/features/ingestions/api'
import { transformationsQuery } from '@/features/transformations/api'
import { Card } from '@/components/ui/Card'
import { JobForm } from '@/features/jobs/JobForm'
import { PageHeader } from '@/components/PageHeader'
import { toJobCreate } from '@/features/jobs/jobs'

export const Route = createFileRoute('/p/$project/jobs/new')({
  // What a job can run.
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(ingestionsQuery(params.project)),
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
