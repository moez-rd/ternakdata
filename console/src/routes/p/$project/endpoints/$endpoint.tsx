import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { catalogsQuery } from '../../../../api/catalogs'
import { ApiError, type Endpoint } from '../../../../api/client'
import {
  consumersQuery,
  endpointQuery,
  useAddConsumer,
  useDeleteEndpoint,
  useRemoveConsumer,
  useRenameEndpoint,
  useUpdateEndpoint,
} from '../../../../api/endpoints'
import { useCanManageProject } from '../../../../api/members'
import { Button } from '../../../../components/Button'
import { Card } from '../../../../components/Card'
import { DeleteForm } from '../../../../components/DeleteForm'
import { Details } from '../../../../components/Details'
import { DisplayNameForm } from '../../../../components/DisplayNameForm'
import { EndpointCall } from '../../../../components/EndpointCall'
import { EndpointForm } from '../../../../components/EndpointForm'
import { ErrorMessage } from '../../../../components/ErrorMessage'
import { WhoCells } from '../../../../components/WhoCells'
import { useWhoFields } from '../../../../components/WhoFields'
import { typeLabel } from '../../../../lib/endpoints'
import { formatDateTime } from '../../../../lib/format'

export const Route = createFileRoute('/p/$project/endpoints/$endpoint')({
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(endpointQuery(params.project, params.endpoint)),
        context.queryClient.ensureQueryData(consumersQuery(params.project, params.endpoint)),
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
  const { project: projectSlug, endpoint: slug } = Route.useParams()
  const { data: endpoint } = useSuspenseQuery(endpointQuery(projectSlug, slug))
  const navigate = useNavigate()
  const rename = useRenameEndpoint(projectSlug, slug)
  const remove = useDeleteEndpoint(projectSlug, slug)
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <EndpointDetails endpoint={endpoint} />
      <EndpointCall
        // Again from empty when its parameters change.
        key={endpoint.updated_at}
        project={projectSlug}
        slug={slug}
        parameters={endpoint.parameters}
        maxRows={endpoint.max_rows}
      />
      <ConsumersCard projectSlug={projectSlug} slug={slug} />
      {canManage && (
        <>
          <SettingsCard projectSlug={projectSlug} endpoint={endpoint} />
          <DisplayNameForm displayName={endpoint.display_name} rename={rename} />
          <DeleteForm
            noun="endpoint"
            slug={slug}
            remove={remove}
            onDeleted={() =>
              navigate({
                to: '/p/$project/endpoints',
                params: { project: projectSlug },
              })
            }
          >
            <p>This deletes the endpoint: its consumers can no longer call it.</p>
          </DeleteForm>
        </>
      )}
    </>
  )
}

function EndpointDetails({ endpoint }: { endpoint: Endpoint }) {
  return (
    <Card>
      <h2>{endpoint.display_name}</h2>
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

function ConsumersCard({ projectSlug, slug }: { projectSlug: string; slug: string }) {
  const { data: consumers } = useSuspenseQuery(consumersQuery(projectSlug, slug))
  const canManage = useCanManageProject(projectSlug)
  const remove = useRemoveConsumer(projectSlug, slug)

  return (
    <Card>
      <h2>Consumers</h2>
      <p className="text-muted">
        Who may call this endpoint besides the project's members: people, or apps with a service
        account. They see this endpoint and how to call it, not its query, and nothing else of the
        project.
        {!canManage && ' The project owners add them.'}
      </p>
      {consumers.length === 0 ? (
        <p className="text-muted">Nobody outside the project yet.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Email</th>
              <th>Since</th>
              {canManage && <th aria-label="Actions" />}
            </tr>
          </thead>
          <tbody>
            {consumers.map((consumer) => (
              <tr key={consumer.user_id}>
                <WhoCells who={consumer} />
                <td>{formatDateTime(consumer.added_at)}</td>
                {canManage && (
                  <td>
                    <Button
                      type="button"
                      variant="quiet"
                      disabled={remove.isPending}
                      onClick={() => remove.mutate(consumer.user_id)}
                    >
                      Remove
                    </Button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <ErrorMessage error={remove.error} />
      {canManage && <AddConsumerForm projectSlug={projectSlug} slug={slug} />}
    </Card>
  )
}

function AddConsumerForm({ projectSlug, slug }: { projectSlug: string; slug: string }) {
  const add = useAddConsumer(projectSlug, slug)
  const { who, fields, reset } = useWhoFields()

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    add.mutate(who, { onSuccess: reset })
  }

  return (
    <form onSubmit={onSubmit}>
      <h3>Add a consumer</h3>
      {fields}
      <ErrorMessage error={add.error} />
      <Button type="submit" disabled={add.isPending}>
        {add.isPending ? 'Adding…' : 'Add consumer'}
      </Button>
    </form>
  )
}

function SettingsCard({ projectSlug, endpoint }: { projectSlug: string; endpoint: Endpoint }) {
  const update = useUpdateEndpoint(projectSlug, endpoint.slug)
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(projectSlug))
  const [editing, setEditing] = useState(false)

  if (!editing) {
    return (
      <Card>
        <h2>Settings</h2>
        <p className="text-muted">
          Change the query, its parameters, the description or the most rows per call. Its consumers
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
  const { project: projectSlug, endpoint: slug } = Route.useParams()

  return (
    <Card>
      <h2>Endpoint not found</h2>
      <p>
        There is no endpoint with the slug <code>{slug}</code> in this project.
      </p>
      <Link to="/p/$project/endpoints" params={{ project: projectSlug }}>
        Back to endpoints
      </Link>
    </Card>
  )
}
