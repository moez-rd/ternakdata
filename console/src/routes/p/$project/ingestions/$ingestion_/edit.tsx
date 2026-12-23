import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, notFound, useNavigate } from '@tanstack/react-router'
import { ApiError, fieldError, type Ingestion } from '@/api/client'
import { FormNotice, FormPage } from '@/components/templates/FormPage'
import { NameSection } from '@/components/templates/FormReview'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { ingestionQuery, useUpdateIngestion } from '@/features/ingestions/api'
import { IngestionNotFound } from '@/features/ingestions/IngestionNotFound'
import {
  DataSection,
  DestinationSection,
  SourceSection,
} from '@/features/ingestions/IngestionSections'
import { loadIngestionForm, useIngestionForm } from '@/features/ingestions/useIngestionForm'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { useDirty } from '@/lib/useDirty'

export const Route = createFileRoute('/p/$project/ingestions/$ingestion_/edit')({
  staticData: { template: true },
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(ingestionQuery(params.project, params.ingestion)),
        loadIngestionForm(context.queryClient, params.project),
      ])
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: NotFound,
  component: EditIngestionPage,
})

const TITLE = 'Edit ingestion'

function NotFound() {
  return <IngestionNotFound id={Route.useParams().ingestion} />
}

function EditIngestionPage() {
  const { project, ingestion: id } = Route.useParams()
  const { data: ingestion } = useSuspenseQuery(ingestionQuery(project, id))
  const projectCrumb = useProjectCrumb(project)
  const canManage = useCanManageProject(project)
  const breadcrumb: BreadcrumbItem[] = [
    projectCrumb,
    { label: 'Ingestions', to: '/p/$project/ingestions', params: { project } },
    {
      label: ingestion.display_name,
      to: '/p/$project/ingestions/$ingestion',
      params: { project, ingestion: id },
    },
    { label: 'Edit' },
  ]
  if (!canManage) {
    return (
      <FormNotice breadcrumb={breadcrumb} title={TITLE}>
        <p className="m-0 text-muted">Only the project owners change an ingestion.</p>
      </FormNotice>
    )
  }
  return <EditIngestion key={id} project={project} ingestion={ingestion} breadcrumb={breadcrumb} />
}

function EditIngestion({
  project,
  ingestion,
  breadcrumb,
}: {
  project: string
  ingestion: Ingestion
  breadcrumb: BreadcrumbItem[]
}) {
  const navigate = useNavigate()
  const form = useIngestionForm(project, ingestion)
  const update = useUpdateIngestion(project, ingestion.id)
  const dirty = useDirty(form.typed)
  // Until its page opens: once saved, the grant is given first.
  const saving = update.isPending || update.isSuccess
  const detail = {
    to: '/p/$project/ingestions/$ingestion',
    params: { project, ingestion: ingestion.id },
  } as const
  const nameError = fieldError(update.error, 'display_name')

  function onSubmit() {
    update.mutate(form.request, {
      onSuccess: async () => {
        await form.offer.give()
        await navigate({ ...detail, search: { saved: true }, ignoreBlocker: true })
      },
    })
  }

  return (
    <FormPage
      breadcrumb={breadcrumb}
      title={TITLE}
      submitLabel={saving ? 'Saving…' : 'Save changes'}
      pending={saving}
      problem={form.problem}
      error={nameError ? null : update.error}
      cancel={detail}
      dirty={dirty}
      onSubmit={onSubmit}
    >
      <NameSection
        value={form.values.displayName}
        error={nameError}
        onChange={(displayName) => {
          update.reset()
          form.change({ displayName })
        }}
      />
      <SourceSection form={form} />
      <DataSection form={form} />
      <DestinationSection form={form} />
    </FormPage>
  )
}
