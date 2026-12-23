import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, notFound, useNavigate } from '@tanstack/react-router'
import { ApiError, fieldError, type Job } from '@/api/client'
import { FormNotice, FormPage } from '@/components/templates/FormPage'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { jobQuery, useUpdateJob } from '@/features/jobs/api'
import { JobNotFound } from '@/features/jobs/JobNotFound'
import { JobSections } from '@/features/jobs/JobSections'
import { loadJobForm, useJobForm } from '@/features/jobs/useJobForm'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { useDirty } from '@/lib/useDirty'

export const Route = createFileRoute('/p/$project/jobs/$job_/edit')({
  staticData: { template: true },
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(jobQuery(params.project, params.job)),
        loadJobForm(context.queryClient, params.project),
      ])
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: NotFound,
  component: EditJobPage,
})

const TITLE = 'Edit job'

function NotFound() {
  return <JobNotFound id={Route.useParams().job} />
}

function EditJobPage() {
  const { project, job: id } = Route.useParams()
  const { data: job } = useSuspenseQuery(jobQuery(project, id))
  const projectCrumb = useProjectCrumb(project)
  const canManage = useCanManageProject(project)
  const breadcrumb: BreadcrumbItem[] = [
    projectCrumb,
    { label: 'Jobs', to: '/p/$project/jobs', params: { project } },
    { label: job.display_name, to: '/p/$project/jobs/$job', params: { project, job: id } },
    { label: 'Edit' },
  ]
  if (!canManage) {
    return (
      <FormNotice breadcrumb={breadcrumb} title={TITLE}>
        <p className="m-0 text-muted">Only the project owners change a job.</p>
      </FormNotice>
    )
  }
  return <EditJob key={id} project={project} job={job} breadcrumb={breadcrumb} />
}

function EditJob({
  project,
  job,
  breadcrumb,
}: {
  project: string
  job: Job
  breadcrumb: BreadcrumbItem[]
}) {
  const navigate = useNavigate()
  const form = useJobForm(project, job)
  const update = useUpdateJob(project, job.id)
  const dirty = useDirty(form.values)
  // Until its page opens.
  const saving = update.isPending || update.isSuccess
  const detail = { to: '/p/$project/jobs/$job', params: { project, job: job.id } } as const
  const refusedName = fieldError(update.error, 'display_name')
  // Not about another name typed since.
  const isSent = update.variables?.display_name === form.changes.display_name

  return (
    <FormPage
      breadcrumb={breadcrumb}
      title={TITLE}
      submitLabel={saving ? 'Saving…' : 'Save settings'}
      pending={saving}
      check={form.check}
      error={refusedName ? null : update.error}
      cancel={detail}
      dirty={dirty}
      onSubmit={() =>
        update.mutate(form.changes, {
          onSuccess: () => navigate({ ...detail, search: { saved: true }, ignoreBlocker: true }),
        })
      }
    >
      <JobSections form={form} nameError={isSent ? refusedName : null} />
    </FormPage>
  )
}
