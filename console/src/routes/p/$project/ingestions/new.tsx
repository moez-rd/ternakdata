import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { fieldError } from '@/api/client'
import { FormNotice, FormPage, type FormStep } from '@/components/templates/FormPage'
import { NameSection, SummarySection } from '@/components/templates/FormReview'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { useCreateIngestion } from '@/features/ingestions/api'
import { placeOf } from '@/features/ingestions/ingestionForm'
import {
  DataSection,
  DestinationSection,
  SourceSection,
} from '@/features/ingestions/IngestionSections'
import { summaryOf } from '@/features/ingestions/ingestionSummary'
import {
  loadIngestionForm,
  useIngestionForm,
  type IngestionForm,
} from '@/features/ingestions/useIngestionForm'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { useDirty } from '@/lib/useDirty'

const STEPS = ['source', 'data', 'destination', 'review'] as const

type NewIngestionSearch = {
  /** From the catalog explorer's Load into table: the volume, as catalog.namespace.volume, and
   * a folder in it, to read. */
  volume?: string
  path?: string
  /** The step shown; none for the first. */
  step?: (typeof STEPS)[number]
}

export const Route = createFileRoute('/p/$project/ingestions/new')({
  staticData: { template: true },
  validateSearch: (search: Record<string, unknown>): NewIngestionSearch => ({
    volume: typeof search.volume === 'string' ? search.volume : undefined,
    path: typeof search.path === 'string' ? search.path : undefined,
    step: STEPS.find((step) => step === search.step),
  }),
  loader: ({ context, params }) => loadIngestionForm(context.queryClient, params.project),
  component: NewIngestionPage,
})

const TITLE = 'Create ingestion'

function NewIngestionPage() {
  const { project } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const canManage = useCanManageProject(project)
  const breadcrumb: BreadcrumbItem[] = [
    projectCrumb,
    { label: 'Ingestions', to: '/p/$project/ingestions', params: { project } },
    { label: 'Create' },
  ]
  if (!canManage) {
    return (
      <FormNotice breadcrumb={breadcrumb} title={TITLE}>
        <p className="m-0 text-muted">Only the project owners create ingestions.</p>
      </FormNotice>
    )
  }
  return <CreateIngestion project={project} breadcrumb={breadcrumb} />
}

function CreateIngestion({
  project,
  breadcrumb,
}: {
  project: string
  breadcrumb: BreadcrumbItem[]
}) {
  const navigate = useNavigate()
  const { volume, path, step } = Route.useSearch()
  const form = useIngestionForm(project, null, { volume, path })
  const create = useCreateIngestion(project)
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
          An ingestion writes to a catalog, and this project has no active one. Create it in the{' '}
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
      to: '/p/$project/ingestions/new',
      params: { project },
      search: { volume, path, step: index === 0 ? undefined : STEPS[index] },
    })
  }

  function onSubmit() {
    create.mutate(form.request, {
      onSuccess: async (ingestion) => {
        await form.offer.give()
        await navigate({
          to: '/p/$project/ingestions/$ingestion',
          params: { project, ingestion: ingestion.id },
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
      problem={[problems.source, problems.data, problems.destination, form.problem][current]}
      error={nameError ? null : create.error}
      cancel={{ to: '/p/$project/ingestions', params: { project } }}
      dirty={dirty}
      steps={{ items: stepsOf(form), current, onGo: go }}
      onSubmit={onSubmit}
    >
      {current === 0 && <SourceSection form={form} />}
      {current === 1 && <DataSection form={form} />}
      {current === 2 && <DestinationSection form={form} />}
      {current === 3 && (
        <>
          <NameSection
            value={form.values.displayName}
            hint="Suggested from what it reads. You can change it later."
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

function stepsOf(form: IngestionForm): FormStep[] {
  const { values, connection, items, files } = form
  const python = values.from === 'python'
  const noun = files ? 'set of files' : 'table'
  const nouns = files ? 'sets of files' : 'tables'
  return [
    {
      label: 'Source',
      value: python
        ? 'Python code'
        : values.from === 'volume'
          ? values.sourceVolume
          : connection?.display_name,
    },
    python
      ? { label: 'Code', value: values.python.main }
      : { label: 'Data', value: `${items.length} ${items.length === 1 ? noun : nouns}` },
    { label: 'Destination', value: placeOf(form.request) },
    { label: 'Review' },
  ]
}
