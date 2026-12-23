import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { FormPage } from '@/components/templates/FormPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import { Banner } from '@/components/ui/Banner'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { ingestionsQuery } from '@/features/ingestions/api'
import { jobsQuery, useCreateJob } from '@/features/jobs/api'
import { JobFormSections } from '@/features/jobs/JobForm'
import { toJobCreate } from '@/features/jobs/jobs'
import { useJobForm } from '@/features/jobs/useJobForm'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { transformationsQuery } from '@/features/transformations/api'

export const Route = createFileRoute('/p/$project/jobs/new')({
  staticData: { template: true },
  // What a job can run, or start after.
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(ingestionsQuery(params.project)),
      context.queryClient.ensureQueryData(transformationsQuery(params.project)),
      context.queryClient.ensureQueryData(jobsQuery(params.project)),
    ]),
  component: NewJobPage,
})

function NewJobPage() {
  const { project } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const canManage = useCanManageProject(project)
  const breadcrumb: BreadcrumbItem[] = [
    projectCrumb,
    { label: 'Jobs', to: '/p/$project/jobs', params: { project } },
    { label: 'Create' },
  ]

  if (!canManage) {
    return (
      <div className="flex max-w-[640px] flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={breadcrumb} title="Create job" />
        <p className="m-0 text-muted">Only the project owners create jobs.</p>
      </div>
    )
  }

  return <CreateJobForm project={project} breadcrumb={breadcrumb} />
}

function CreateJobForm({
  project,
  breadcrumb,
}: {
  project: string
  breadcrumb: BreadcrumbItem[]
}) {
  const navigate = useNavigate()
  const create = useCreateJob(project)
  const form = useJobForm(project)

  if (!form.hasTargets) {
    return (
      <div className="flex max-w-[640px] flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={breadcrumb} title="Create job" />
        <Banner tone="info" className="mb-0">
          A job runs an{' '}
          <Link to="/p/$project/ingestions" params={{ project }}>
            ingestion
          </Link>{' '}
          or a{' '}
          <Link to="/p/$project/transformations" params={{ project }}>
            transformation
          </Link>
          . Create one of those first.
        </Banner>
      </div>
    )
  }

  return (
    <FormPage
      breadcrumb={breadcrumb}
      title="Create job"
      submitLabel={create.isPending ? 'Creating…' : 'Create job'}
      pending={create.isPending || form.submitDisabled}
      error={create.error}
      cancel={{ to: '/p/$project/jobs', params: { project } }}
      onSubmit={(event) => {
        event.preventDefault()
        create.mutate(toJobCreate(form.buildValues()), {
          onSuccess: (job) =>
            navigate({
              to: '/p/$project/jobs/$job',
              params: { project, job: job.id },
              search: { created: true },
            }),
        })
      }}
    >
      <JobFormSections form={form} />
    </FormPage>
  )
}
