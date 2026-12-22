import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, useNavigate } from '@tanstack/react-router'
import { FormPage } from '@/components/templates/FormPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { catalogsQuery } from '@/features/catalogs/api'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { shareQuery, useCreateEndpoint } from '@/features/sharing/api'
import { EndpointFormSections } from '@/features/sharing/EndpointForm'
import { useEndpointForm } from '@/features/sharing/useEndpointForm'

export const Route = createFileRoute('/p/$project/sharing/$share/endpoints/new')({
  staticData: { template: true },
  // The share, and the catalogs its query may read.
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(shareQuery(params.project, params.share)),
      context.queryClient.ensureQueryData(catalogsQuery(params.project)),
    ]),
  component: NewEndpointPage,
})

function NewEndpointPage() {
  const { project, share } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { data: shareRead } = useSuspenseQuery(shareQuery(project, share))
  const canManage = useCanManageProject(project)
  const breadcrumb: BreadcrumbItem[] = [
    projectCrumb,
    { label: 'Data sharing', to: '/p/$project/sharing', params: { project } },
    { label: shareRead.display_name, to: '/p/$project/sharing/$share', params: { project, share } },
    { label: 'Create endpoint' },
  ]

  if (!canManage) {
    return (
      <div className="flex max-w-[640px] flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={breadcrumb} title="Create endpoint" />
        <p className="m-0 text-muted">Only the project owners create endpoints.</p>
      </div>
    )
  }

  return <CreateEndpointForm project={project} share={share} breadcrumb={breadcrumb} />
}

function CreateEndpointForm({
  project,
  share,
  breadcrumb,
}: {
  project: string
  share: string
  breadcrumb: BreadcrumbItem[]
}) {
  const navigate = useNavigate()
  const create = useCreateEndpoint(project, share)
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(project))
  const activeCatalogs = catalogs.filter((c) => c.status === 'active').map((c) => c.sql_name)
  const form = useEndpointForm()

  return (
    <FormPage
      breadcrumb={breadcrumb}
      title="Create endpoint"
      submitLabel={create.isPending ? 'Creating…' : 'Create endpoint'}
      pending={create.isPending}
      error={create.error}
      cancel={{ to: '/p/$project/sharing/$share', params: { project, share } }}
      onSubmit={(event) => {
        event.preventDefault()
        create.mutate(form.buildValues(), {
          onSuccess: (endpoint) =>
            navigate({
              to: '/p/$project/sharing/$share/endpoints/$endpoint',
              params: { project, share, endpoint: endpoint.id },
              search: { created: true },
            }),
        })
      }}
    >
      <EndpointFormSections form={form} catalogs={activeCatalogs} />
    </FormPage>
  )
}
