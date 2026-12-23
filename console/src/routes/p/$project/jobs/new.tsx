import { createFileRoute, useNavigate } from '@tanstack/react-router'
import { fieldError } from '@/api/client'
import { FormNotice, FormPage } from '@/components/templates/FormPage'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { useCreateJob } from '@/features/jobs/api'
import { JobSections } from '@/features/jobs/JobSections'
import { newJobSearch, type CodeValues } from '@/features/jobs/jobForm'
import { loadJobForm, loadStartCode, useJobForm } from '@/features/jobs/useJobForm'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { useDirty } from '@/lib/useDirty'

export const Route = createFileRoute('/p/$project/jobs/new')({
  staticData: { template: true },
  validateSearch: newJobSearch,
  loaderDeps: ({ search }) => search,
  loader: async ({ context: { queryClient }, params: { project }, deps }) => {
    const [startCode] = await Promise.all([
      loadStartCode(queryClient, project, deps),
      loadJobForm(queryClient, project),
    ])
    return { startCode }
  },
  component: NewJobPage,
})

const TITLE = 'Create job'

function NewJobPage() {
  const { project } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const canManage = useCanManageProject(project)
  const { startCode } = Route.useLoaderData()
  const breadcrumb: BreadcrumbItem[] = [
    projectCrumb,
    { label: 'Jobs', to: '/p/$project/jobs', params: { project } },
    { label: 'Create' },
  ]
  if (!canManage) {
    return (
      <FormNotice breadcrumb={breadcrumb} title={TITLE}>
        <p className="m-0 text-muted">Only the project owners create jobs.</p>
      </FormNotice>
    )
  }
  return <CreateJob project={project} breadcrumb={breadcrumb} startCode={startCode} />
}

function CreateJob({
  project,
  breadcrumb,
  startCode,
}: {
  project: string
  breadcrumb: BreadcrumbItem[]
  startCode: CodeValues
}) {
  const navigate = useNavigate()
  const form = useJobForm(project, null, startCode)
  const create = useCreateJob(project)
  const dirty = useDirty(form.values)
  // Until its page opens.
  const creating = create.isPending || create.isSuccess
  const publishes = form.values.runs === 'script' && form.values.code.from === 'workspace'
  const refusedName = fieldError(create.error, 'display_name')
  // Not about another name typed since.
  const isSent = create.variables?.display_name === form.request.display_name

  return (
    <FormPage
      breadcrumb={breadcrumb}
      title={TITLE}
      submitLabel={creating ? 'Creating…' : publishes ? 'Create and publish' : TITLE}
      note={publishes && 'Also publishes version 1 of the code.'}
      pending={creating}
      check={form.check}
      error={refusedName ? null : create.error}
      cancel={{ to: '/p/$project/jobs', params: { project } }}
      dirty={dirty}
      onSubmit={() =>
        create.mutate(form.request, {
          onSuccess: (job) =>
            navigate({
              to: '/p/$project/jobs/$job',
              params: { project, job: job.id },
              search: { created: true },
              ignoreBlocker: true,
            }),
        })
      }
    >
      <JobSections form={form} nameError={isSent ? refusedName : null} />
    </FormPage>
  )
}
