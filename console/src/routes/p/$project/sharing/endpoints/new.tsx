import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, useNavigate } from '@tanstack/react-router'
import { FormPage } from '@/components/templates/FormPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { catalogsQuery } from '@/features/catalogs/api'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { serviceAccountsQuery } from '@/features/service-accounts/api'
import { useCreateEndpoint } from '@/features/sharing/api'
import { EndpointFormSections } from '@/features/sharing/EndpointForm'
import { useEndpointForm } from '@/features/sharing/useEndpointForm'

export const Route = createFileRoute('/p/$project/sharing/endpoints/new')({
  staticData: { template: true },
  // The catalogs its query may read, and the accounts it may run as.
  loader: ({ context: { queryClient }, params: { project } }) =>
    Promise.all([
      queryClient.ensureQueryData(catalogsQuery(project)),
      queryClient.ensureQueryData(serviceAccountsQuery(project)),
    ]),
  component: NewEndpointPage,
})

function NewEndpointPage() {
  const { project } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const canManage = useCanManageProject(project)
  const breadcrumb: BreadcrumbItem[] = [
    projectCrumb,
    { label: 'Data sharing', to: '/p/$project/sharing/endpoints', params: { project } },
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

  return <CreateEndpointForm project={project} breadcrumb={breadcrumb} />
}

function CreateEndpointForm({
  project,
  breadcrumb,
}: {
  project: string
  breadcrumb: BreadcrumbItem[]
}) {
  const navigate = useNavigate()
  const create = useCreateEndpoint(project)
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(project))
  const activeCatalogs = catalogs.filter((c) => c.status === 'active').map((c) => c.sql_name)
  const form = useEndpointForm()

  return (
    <FormPage
      breadcrumb={breadcrumb}
      title="Create endpoint"
      submitLabel={create.isPending ? 'Creating…' : 'Create endpoint'}
      pending={create.isPending}
      problem={form.problem}
      error={create.error}
      cancel={{ to: '/p/$project/sharing/endpoints', params: { project } }}
      onSubmit={(event) => {
        event.preventDefault()
        create.mutate(form.buildValues(), {
          onSuccess: (endpoint) =>
            navigate({
              to: '/p/$project/sharing/endpoints/$endpoint',
              params: { project, endpoint: endpoint.id },
              search: { created: true },
            }),
        })
      }}
    >
      <EndpointFormSections project={project} form={form} catalogs={activeCatalogs} />
    </FormPage>
  )
}
