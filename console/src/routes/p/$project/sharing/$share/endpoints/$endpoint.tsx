import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { catalogsQuery } from '@/features/catalogs/api'
import { ApiError, type Endpoint } from '@/api/client'
import { useCanManageProject } from '@/features/projects/api'
import {
  endpointQuery,
  shareQuery,
  useDeleteEndpoint,
  useRenameEndpoint,
  useUpdateEndpoint,
  type EndpointPlace,
} from '@/features/sharing/api'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { DeleteForm } from '@/components/DeleteForm'
import { Details } from '@/components/ui/Details'
import { DisplayNameForm } from '@/components/DisplayNameForm'
import { EndpointCall } from '@/features/sharing/EndpointCall'
import { EndpointForm } from '@/features/sharing/EndpointForm'
import { Banner } from '@/components/ui/Banner'
import { PageHeader } from '@/components/PageHeader'
import { typeLabel } from '@/features/sharing/endpoints'
import { formatDateTime } from '@/lib/format'

export const Route = createFileRoute('/p/$project/sharing/$share/endpoints/$endpoint')({
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(shareQuery(params.project, params.share)),
        context.queryClient.ensureQueryData(
          endpointQuery(params.project, params.share, params.endpoint),
        ),
        context.queryClient.ensureQueryData(catalogsQuery(params.project)),
      ])
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: EndpointNotFound,
  component: EndpointPage,
})

function EndpointPage() {
  const { project, share, endpoint: slug } = Route.useParams()
  const place: EndpointPlace = { project, share, slug }
  const { data: shareRead } = useSuspenseQuery(shareQuery(project, share))
  const { data: endpoint } = useSuspenseQuery(endpointQuery(project, share, slug))
  const navigate = useNavigate()
  const rename = useRenameEndpoint(project, share, slug)
  const remove = useDeleteEndpoint(project, share, slug)
  const canManage = useCanManageProject(project)

  return (
    <>
      <PageHeader
        back={
          <Link to="/p/$project/sharing/$share" params={{ project, share }}>
            {shareRead.display_name}
          </Link>
        }
        title={endpoint.display_name}
      />
      <EndpointDetails endpoint={endpoint} />
      {shareRead.protocols.includes('http') ? (
        <EndpointCall
          // Again from empty when its parameters change.
          key={endpoint.updated_at}
          place={place}
          parameters={endpoint.parameters}
          maxRows={endpoint.max_rows}
        />
      ) : (
        <Banner tone="info">
          The share does not enable HTTP, so this endpoint cannot be called. Enable it in the
          share&apos;s settings.
        </Banner>
      )}
      {canManage && (
        <>
          <SettingsCard place={place} endpoint={endpoint} />
          <DisplayNameForm displayName={endpoint.display_name} rename={rename} />
          <DeleteForm
            noun="endpoint"
            slug={slug}
            remove={remove}
            onDeleted={() =>
              navigate({ to: '/p/$project/sharing/$share', params: { project, share } })
            }
          >
            <p>This deletes the endpoint: the share&apos;s consumers can no longer call it.</p>
          </DeleteForm>
        </>
      )}
    </>
  )
}

function EndpointDetails({ endpoint }: { endpoint: Endpoint }) {
  return (
    <Card>
      {endpoint.description && <p>{endpoint.description}</p>}
      <Details>
        <dt>Most rows</dt>
        <dd>{endpoint.max_rows.toLocaleString()} per call</dd>
        <dt>Created</dt>
        <dd>{formatDateTime(endpoint.created_at)}</dd>
        <dt>Updated</dt>
        <dd>{formatDateTime(endpoint.updated_at)}</dd>
      </Details>
      <pre className="mt-4 mb-4 max-h-[50vh] overflow-auto rounded-md border border-border bg-bg p-3 text-xs leading-relaxed whitespace-pre-wrap wrap-anywhere">
        {endpoint.sql}
      </pre>
      {endpoint.parameters.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Parameter</th>
              <th>Type</th>
              <th>Default</th>
              <th>Description</th>
            </tr>
          </thead>
          <tbody>
            {endpoint.parameters.map((parameter) => (
              <tr key={parameter.name}>
                <td>
                  <code>{parameter.name}</code>
                </td>
                <td>{typeLabel(parameter.type)}</td>
                <td>
                  {parameter.default === null || parameter.default === undefined ? (
                    <span className="text-muted">required</span>
                  ) : (
                    <code>{parameter.default}</code>
                  )}
                </td>
                <td>{parameter.description}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  )
}

function SettingsCard({ place, endpoint }: { place: EndpointPlace; endpoint: Endpoint }) {
  const update = useUpdateEndpoint(place.project, place.share, place.slug)
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(place.project))
  const [editing, setEditing] = useState(false)

  if (!editing) {
    return (
      <Card>
        <h2>Settings</h2>
        <p className="text-muted">
          Change the query, its parameters, the description or the most rows per call. Its callers
          keep calling the same URL.
        </p>
        <Button type="button" onClick={() => setEditing(true)}>
          Change settings
        </Button>
      </Card>
    )
  }

  return (
    <Card>
      <h2>Settings</h2>
      <EndpointForm
        endpoint={endpoint}
        catalogs={catalogs.filter((c) => c.status === 'active').map((c) => c.slug)}
        pending={update.isPending}
        error={update.error}
        submitLabel="Save settings"
        onSubmit={(values) =>
          update.mutate(
            {
              description: values.description,
              sql: values.sql,
              parameters: values.parameters,
              max_rows: values.max_rows,
            },
            { onSuccess: () => setEditing(false) },
          )
        }
        onCancel={() => {
          update.reset()
          setEditing(false)
        }}
      />
    </Card>
  )
}

function EndpointNotFound() {
  const { project, share, endpoint: slug } = Route.useParams()

  return (
    <Card>
      <h2>Endpoint not found</h2>
      <p>
        There is no endpoint <code>{slug}</code> in share <code>{share}</code> of this project.
      </p>
      <Link to="/p/$project/sharing" params={{ project }}>
        Back to data sharing
      </Link>
    </Card>
  )
}
