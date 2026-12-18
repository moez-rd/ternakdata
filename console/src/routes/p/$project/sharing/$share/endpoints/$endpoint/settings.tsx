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
  type EndpointPlace,
} from '@/features/sharing/api'
import { EndpointFormSections } from '@/features/sharing/EndpointForm'
import { useEndpointForm } from '@/features/sharing/useEndpointForm'

export const Route = createFileRoute('/p/$project/sharing/$share/endpoints/$endpoint/settings')({
  component: EndpointSettings,
})

function EndpointSettings() {
  const { project, share, endpoint: slug } = Route.useParams()
  const place: EndpointPlace = { project, share, slug }
  const { data: endpoint } = useSuspenseQuery(endpointQuery(project, share, slug))
  const canManage = useCanManageProject(project)
  const rename = useRenameEndpoint(project, share, slug)

  if (!canManage) {
    return <p className="m-0 text-muted">Only the project owners change an endpoint.</p>
  }

  return (
    <div className="flex max-w-[40rem] flex-col gap-4">
      <SettingsForm place={place} endpoint={endpoint} />
      <DisplayNameForm displayName={endpoint.display_name} rename={rename} />
    </div>
  )
}

function SettingsForm({ place, endpoint }: { place: EndpointPlace; endpoint: Endpoint }) {
  const update = useUpdateEndpoint(place.project, place.share, place.slug)
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(place.project))
  const activeCatalogs = catalogs.filter((c) => c.status === 'active').map((c) => c.slug)
  const form = useEndpointForm(endpoint)

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        const values = form.buildValues()
        update.mutate(
          {
            description: values.description,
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
      <EndpointFormSections form={form} catalogs={activeCatalogs} />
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
