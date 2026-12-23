import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, notFound, useNavigate } from '@tanstack/react-router'
import { ApiError, fieldError, type Transformation } from '@/api/client'
import { FormNotice, FormPage } from '@/components/templates/FormPage'
import { NameSection } from '@/components/templates/FormReview'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { transformationQuery, useUpdateTransformation } from '@/features/transformations/api'
import { TransformationNotFound } from '@/features/transformations/TransformationNotFound'
import {
  CodeSection,
  DestinationSection,
  SettingsSection,
} from '@/features/transformations/TransformationSections'
import { loadTransformationForm, useTransformationForm } from '@/features/transformations/useTransformationForm'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { useDirty } from '@/lib/useDirty'

export const Route = createFileRoute('/p/$project/transformations/$transformation_/edit')({
  staticData: { template: true },
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(transformationQuery(params.project, params.transformation)),
        loadTransformationForm(context.queryClient, params.project),
      ])
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: NotFound,
  component: EditTransformationPage,
})

const TITLE = 'Edit transformation'

function NotFound() {
  return <TransformationNotFound id={Route.useParams().transformation} />
}

function EditTransformationPage() {
  const { project, transformation: id } = Route.useParams()
  const { data: transformation } = useSuspenseQuery(transformationQuery(project, id))
  const projectCrumb = useProjectCrumb(project)
  const canManage = useCanManageProject(project)
  const breadcrumb: BreadcrumbItem[] = [
    projectCrumb,
    { label: 'Transformations', to: '/p/$project/transformations', params: { project } },
    {
      label: transformation.display_name,
      to: '/p/$project/transformations/$transformation',
      params: { project, transformation: id },
    },
    { label: 'Edit' },
  ]
  if (!canManage) {
    return (
      <FormNotice breadcrumb={breadcrumb} title={TITLE}>
        <p className="m-0 text-muted">Only the project owners change a transformation.</p>
      </FormNotice>
    )
  }
  return <EditTransformation key={id} project={project} transformation={transformation} breadcrumb={breadcrumb} />
}

function EditTransformation({
  project,
  transformation,
  breadcrumb,
}: {
  project: string
  transformation: Transformation
  breadcrumb: BreadcrumbItem[]
}) {
  const navigate = useNavigate()
  const form = useTransformationForm(project, transformation)
  const update = useUpdateTransformation(project, transformation.id)
  const dirty = useDirty(form.typed)
  // Until its page opens: once saved, the grant is given first.
  const saving = update.isPending || update.isSuccess
  const detail = {
    to: '/p/$project/transformations/$transformation',
    params: { project, transformation: transformation.id },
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
      <CodeSection form={form} />
      <SettingsSection form={form} />
      <DestinationSection form={form} />
    </FormPage>
  )
}
