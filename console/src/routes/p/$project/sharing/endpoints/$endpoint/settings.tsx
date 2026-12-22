import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import type { Endpoint } from '@/api/client'
import { DisplayNameForm } from '@/components/DisplayNameForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { catalogsQuery } from '@/features/catalogs/api'
import { useCanManageProject } from '@/features/projects/api'
import {
  endpointQuery,
  useRenameEndpoint,
  useUpdateEndpoint,
} from '@/features/sharing/api'
import { collectionNames } from '@/features/sharing/endpoints'
import { EndpointFormSections } from '@/features/sharing/EndpointForm'
import { useEndpointForm } from '@/features/sharing/useEndpointForm'

export const Route = createFileRoute('/p/$project/sharing/endpoints/$endpoint/settings')({
  component: EndpointSettings,
})

function EndpointSettings() {
  const { project, endpoint: id } = Route.useParams()
  const { data: endpoint } = useSuspenseQuery(endpointQuery(project, id))
  const canManage = useCanManageProject(project)
  const rename = useRenameEndpoint(project, id)

  if (!canManage) {
    return <p className="m-0 text-muted">Only the project owners change an endpoint.</p>
  }

  return (
    <div className="flex max-w-[40rem] flex-col gap-4">
      {endpoint.collections.length > 0 && (
        <Banner tone="info" className="mb-0">
          In <strong>{collectionNames(endpoint.collections)}</strong>: a change here reaches their
          consumers at once.
        </Banner>
      )}
      <SettingsForm project={project} endpoint={endpoint} />
      <DisplayNameForm displayName={endpoint.display_name} rename={rename} />
    </div>
  )
}

function SettingsForm({ project, endpoint }: { project: string; endpoint: Endpoint }) {
  const update = useUpdateEndpoint(project, endpoint.id)
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(project))
  const activeCatalogs = catalogs.filter((c) => c.status === 'active').map((c) => c.sql_name)
  const form = useEndpointForm(endpoint)

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        const values = form.buildValues()
        update.mutate(
          {
            description: values.description,
            run_as_id: values.run_as_id,
            sql: values.sql,
            parameters: values.parameters,
            max_rows: values.max_rows,
          },
          {
            onSuccess: (updated) => form.syncFrom(updated),
          },
        )
      }}
      className="flex flex-col gap-4"
    >
      <EndpointFormSections project={project} form={form} catalogs={activeCatalogs} />
      {update.isSuccess && !update.isPending && (
        <Banner tone="ok" role="status" className="mb-0" onDismiss={() => update.reset()}>
          Settings saved.
        </Banner>
      )}
      <ErrorMessage error={update.error} />
      <div>
        <Button type="submit" disabled={update.isPending}>
          {update.isPending ? 'Saving…' : 'Save settings'}
        </Button>
      </div>
    </form>
  )
}
