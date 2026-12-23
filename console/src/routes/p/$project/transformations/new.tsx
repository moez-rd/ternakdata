import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { fieldError, type TransformationCreate } from '@/api/client'
import { FormNotice, FormPage, type FormStep } from '@/components/templates/FormPage'
import { NameSection, SummarySection } from '@/components/templates/FormReview'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { useCreateTransformation } from '@/features/transformations/api'
import {
  CodeSection,
  DestinationSection,
  SettingsSection,
} from '@/features/transformations/TransformationSections'
import { summaryOf } from '@/features/transformations/transformationSummary'
import {
  loadTransformationForm,
  useTransformationForm,
  type TransformationForm,
} from '@/features/transformations/useTransformationForm'
import { useDirty } from '@/lib/useDirty'

const STEPS = ['code', 'settings', 'destination', 'review'] as const

export const Route = createFileRoute('/p/$project/transformations/new')({
  staticData: { template: true },
  validateSearch: (
    search: Record<string, unknown>,
  ): { /** The step shown; none for the first. */ step?: (typeof STEPS)[number] } => ({
    step: STEPS.find((step) => step === search.step),
  }),
  loader: ({ context, params }) => loadTransformationForm(context.queryClient, params.project),
  component: NewTransformationPage,
})

const TITLE = 'Create transformation'

function NewTransformationPage() {
  const { project } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const canManage = useCanManageProject(project)
  const breadcrumb: BreadcrumbItem[] = [
    projectCrumb,
    { label: 'Transformations', to: '/p/$project/transformations', params: { project } },
    { label: 'Create' },
  ]
  if (!canManage) {
    return (
      <FormNotice breadcrumb={breadcrumb} title={TITLE}>
        <p className="m-0 text-muted">Only the project owners create transformations.</p>
      </FormNotice>
    )
  }
  return <CreateTransformation project={project} breadcrumb={breadcrumb} />
}

function CreateTransformation({
  project,
  breadcrumb,
}: {
  project: string
  breadcrumb: BreadcrumbItem[]
}) {
  const navigate = useNavigate()
  const { step } = Route.useSearch()
  const form = useTransformationForm(project, null)
  const create = useCreateTransformation(project)
  const dirty = useDirty(form.typed)
  // Until its page opens: once created, the grant is given first.
  const creating = create.isPending || create.isSuccess
  // The furthest step reached. A reload empties the form, so it starts again at the first.
  const [reached, setReached] = useState(0)
  const current = Math.min(step ? STEPS.indexOf(step) : 0, reached)
  const { problems } = form
  const nameError = fieldError(create.error, 'display_name')

  if (form.catalogs.length === 0) {
    return (
      <FormNotice breadcrumb={breadcrumb} title={TITLE}>
        <p className="inline-links m-0 text-muted">
          A transformation writes to a catalog, and this project has no active one. Create it in
          the{' '}
          <Link to="/p/$project/catalog" params={{ project }}>
            catalog explorer
          </Link>{' '}
          first.
        </p>
      </FormNotice>
    )
  }

  function go(index: number) {
    setReached(Math.max(reached, index))
    void navigate({
      to: '/p/$project/transformations/new',
      params: { project },
      search: { step: index === 0 ? undefined : STEPS[index] },
    })
  }

  function onSubmit() {
    create.mutate({ ...form.request, kind: form.kind.kind } as TransformationCreate, {
      onSuccess: async (transformation) => {
        await form.offer.give()
        await navigate({
          to: '/p/$project/transformations/$transformation',
          params: { project, transformation: transformation.id },
          search: { created: true },
          ignoreBlocker: true,
        })
      },
    })
  }

  return (
    <FormPage
      breadcrumb={breadcrumb}
      title={TITLE}
      submitLabel={creating ? 'Creating…' : TITLE}
      pending={creating}
      problem={[problems.code, problems.settings, problems.destination, form.problem][current]}
      error={nameError ? null : create.error}
      cancel={{ to: '/p/$project/transformations', params: { project } }}
      dirty={dirty}
      steps={{ items: stepsOf(form), current, onGo: go }}
      onSubmit={onSubmit}
    >
      {current === 0 && <CodeSection form={form} />}
      {current === 1 && <SettingsSection form={form} />}
      {current === 2 && <DestinationSection form={form} />}
      {current === 3 && (
        <>
          <NameSection
            value={form.values.displayName}
            hint="Suggested from its code. You can change it later."
            error={nameError}
            onChange={(displayName) => {
              create.reset()
              form.change({ displayName })
            }}
          />
          <SummarySection parts={summaryOf(form)} onEdit={go} />
        </>
      )}
    </FormPage>
  )
}

function stepsOf({ values, kind, source }: TransformationForm): FormStep[] {
  return [
    { label: 'Code', value: `${kind.title}, ${source.title}` },
    { label: 'Settings', value: 'Done' },
    { label: 'Destination', value: `${values.catalog}.${values.namespace}` },
    { label: 'Review' },
  ]
}
